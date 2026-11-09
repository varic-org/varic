"""The ripgrep engine: the invocation, and the `--json` stream it produces.

`_engine_spec` applies the `VARIC_GREP_ENGINE` knob per call over the parent's cached
probe; `_rg_argv` builds the invocation, every flag load-bearing; `_rg_collect` streams
the events into the engine result shape and returns None — never raises — for "this
engine cannot answer this call", after which the caller runs the Python walk.

The PROBE itself (`_rg_probe`, `_reset_rg_probe`, `_rg_spec`) is deliberately NOT here.
It is the family's one piece of mutable module state, rebound through `global`, and both
planes' rg suites pin it by assigning to the module attribute — so it has to live on the
module the tests name, which is `tools` itself. A copy re-exported into this file would
have taken the write while `_rg_spec` kept reading the original.

Re-exported from `tools`; reaches back through `tools_ns.tools`.
"""

import base64
import json
import os
import subprocess

from .ns import tools


def _engine_spec():
    """The rg spec for this call, or None for the Python walk. The env knob is
    read per call so tests and ops can pin an engine without a re-import."""
    if os.environ.get('VARIC_GREP_ENGINE', 'auto').strip().lower() == 'python':
        return None
    return tools._rg_spec()


def _rg_text(node) -> str:
    """A --json path/lines node: {'text': str} when UTF-8, {'bytes': base64} when
    not. Decoded with errors='replace' — the same policy the Python walk applies,
    so the two engines print an invalid byte the same way."""
    if not isinstance(node, dict):
        return ''
    if 'text' in node:
        return str(node['text'])
    try:
        return base64.b64decode(node.get('bytes') or '').decode('utf-8', 'replace')
    except Exception:  # noqa: BLE001
        return ''


def _rg_argv(argv0, pattern, ext_filter, scope_is_root):
    """The rg invocation. Every flag is load-bearing:
      --no-config/--no-ignore  no config file, no ignore files — rg 14 honours
                               even the GLOBAL ~/.config/git/ignore outside a git
                               repo (measured), and the walk deliberately obeys
                               none of these (the measured comments at the deny
                               sets are about a walk that sees everything);
      --hidden                 dotfiles are searched; dot-DIRS are denied by name;
      --sort path              deterministic order (and one thread), so the 50-cap
                               and the two planes cannot disagree run to run;
      --iglob '!.git'          `.git` in any case, file or directory (`is_dotgit`);
      trailing '/'             on every deny glob: gitignore semantics make it
                               DIRECTORY-only, so a FILE named node_modules is
                               still searched — the walk denies dirnames only;
      anchored '/build/'       top-level only, exactly like the walk's top_level
                               check — and only when the scope IS the root, so an
                               explicitly scoped denied dir (path='build') stays
                               searchable, same as the walk never deny-checking
                               its scope root.
    The extension filter rides on --iglob (case-insensitive, like the walk's
    lowercased endswith; _EXT_SHAPE admits no glob metacharacters, so an ending
    embeds literally). No --max-filesize: rg streams, so the 2 MiB memory motive
    behind the walk's clip is gone and recall widens (the FB-33 direction). No
    -L/--follow: symlinks are never followed, disclosed statically in the facts.
    """
    argv = [argv0, '--no-config', '--no-ignore', '--hidden', '-n', '--json', '--sort', 'path']
    for name in sorted(tools._EXCLUDED_DIRS):
        argv += ['-g', f'!{name}/']
    # `.git` under any CASE (macOS and Windows open `.GIT` as `.git`), and as a FILE too:
    # in a worktree or submodule it is a pointer to a folder elsewhere on disk.
    argv += ['--iglob', '!.git']
    if scope_is_root:
        for name in sorted(tools._EXCLUDED_TOP_LEVEL_DIRS):
            argv += ['-g', f'!/{name}/']
    if ext_filter:
        for ending in sorted(ext_filter):
            argv += ['--iglob', f'*{ending}']
    argv += ['-e', pattern]
    return argv


def _rg_collect(spec, pattern, search_root, root, ext_filter, budget, deadline):
    """Stream ripgrep's --json events into the engine result shape.

    Returns (results, timed_out, files_scanned, skipped_unreadable), or None for
    "this engine cannot answer this call" — spawn failure, a pattern dialect rg
    rejects, any unexpected exception — after which the caller runs the Python
    walk. Falling back is always safe and never raises, which is how grep_code's
    no-exception contract survives gaining a subprocess.

    Facts pinned by measurement (ripgrep 14.1.1, via the claude binary):
      * stdin MUST be DEVNULL: with a readable file inherited as stdin, rg's
        stdin-vs-walk heuristic silently searches STDIN and every search returns
        empty with exit 1 and no error — the confident-wrong failure class this
        module exists to prevent, delivered by the fix for it;
      * begin/end events fire only for files WITH matches (see _search_facts for
        what that does to the wording), so files_scanned here means "files that
        matched" and the report never prints it for this engine;
      * exit code 2 also covers per-file errors — an unreadable directory gives
        exit 2 WITH valid matches — so 2 means "fall back" only when no event
        arrived at all; otherwise stderr lines are counted as unreadable skips,
        matching the walk's onerror counting;
      * a zero-match run still emits a summary event, so "no events at all" is a
        real distinction, not an empty-result artifact;
      * the deadline is polled per MATCH event; the Timer covers the state the
        poll cannot see — a readline blocked on a process that is searching
        without matching — by killing rg, which turns the read into EOF.
    """
    scope_is_root = search_root == root
    rel_prefix = '' if scope_is_root else os.path.relpath(str(search_root), str(root))
    env = {k: v for k, v in os.environ.items() if k != 'RIPGREP_CONFIG_PATH'}
    try:
        proc = subprocess.Popen(
            tools._rg_argv(spec[0], pattern, ext_filter, scope_is_root),
            executable=spec[1],
            cwd=str(search_root),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
        )
    except Exception:  # noqa: BLE001 — no engine failure may escape grep_code
        return None

    killed = tools.threading.Event()

    def _kill():
        killed.set()
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass

    stderr_lines: list[str] = []

    def _drain_stderr():
        # Its own thread so a stderr pipe filling up (a tree full of unreadable
        # directories) can never deadlock the stdout loop.
        try:
            for err_line in proc.stderr:
                if err_line.strip():
                    stderr_lines.append(err_line)
        except Exception:  # noqa: BLE001
            pass

    results: list[str] = []
    timed_out = False
    engine_died = False
    files_scanned = 0
    saw_event = False
    saw_summary = False
    timer = tools.threading.Timer(budget, _kill)
    timer.daemon = True
    drainer = tools.threading.Thread(target=_drain_stderr, daemon=True)
    try:
        timer.start()
        drainer.start()
        for raw in proc.stdout:
            try:
                event = json.loads(raw)
            except ValueError:
                continue  # a line the kill cut in half
            saw_event = True
            etype = event.get('type')
            data = event.get('data') or {}
            if etype == 'end':
                files_scanned += 1
                continue
            if etype == 'summary':
                # The terminal event of every CLEAN run — including zero-match and
                # exit-2-with-unreadable-dirs runs (both measured). Its absence is
                # therefore the completion signal's other half, checked below.
                saw_summary = True
                continue
            if etype != 'match':
                continue
            if tools.time.monotonic() > deadline:
                timed_out = True
                _kill()
                break
            rel = tools._rg_text(data.get('path'))
            if rel_prefix:
                rel = os.path.join(rel_prefix, rel)
            # Clip BEFORE defanging so a megabyte minified line costs 500 chars of regex
            # work, not a megabyte. _MARKER_LOOKALIKE treats the closing bracket as
            # optional, so a marker the clip cut open is still defanged.
            line = tools._clip_line(tools._rg_text(data.get('lines')).rstrip())
            results.append(
                f'{tools._safe_rel(rel)}:{data.get("line_number")}: {tools._defang_markers(line)}'
            )
            if len(results) >= tools._GREP_MAX_RESULTS:
                _kill()
                break
        proc.wait()
    except Exception:  # noqa: BLE001
        _kill()
        try:
            proc.wait()
        except Exception:  # noqa: BLE001
            pass
        return None
    finally:
        timer.cancel()
        drainer.join(timeout=2)
        for pipe in (proc.stdout, proc.stderr):
            try:
                pipe.close()
            except Exception:  # noqa: BLE001
                pass
    if proc.returncode not in (0, 1) and not saw_event and not killed.is_set():
        # Bad pattern dialect / bad invocation: nothing was searched. The walk
        # answers instead — silently, per the FB-34 call — because Python's regex
        # accepts what rg's just refused.
        return None
    if killed.is_set() and not timed_out and len(results) < tools._GREP_MAX_RESULTS:
        # The Timer killed a process that was searching without matching: the
        # budget elapsed with no event in flight to poll against.
        timed_out = True
    if (
        not timed_out
        and len(results) < tools._GREP_MAX_RESULTS
        and not saw_summary
        and proc.returncode not in (0, 1)
    ):
        # rg DIED mid-stream — an outside SIGKILL, a crash, an exit 2 with only
        # partial output. Whatever was streamed is real, but nothing says the
        # traversal finished, and "covered the complete set" on a corpse's output
        # is the R135 defect itself (found adversarially, reproduced with a fake
        # rg that emits genuine events then dies). Complete needs the summary
        # event or a clean exit; everything else is INCOMPLETE — and a death is
        # its OWN ending, not folded into timed_out, so the message never blames
        # a budget that did not fire (round two of the same review).
        engine_died = True
    return results, timed_out, engine_died, files_scanned, len(stderr_lines)
