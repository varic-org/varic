"""grep_code's THIRD engine: `git grep` over a ref.

Same contract as the ripgrep and Python-walk engines — collect rows, let `grep_code`
assemble every user-facing sentence.
"""

import subprocess
import threading
import time

from .ns import refscope

# ── grep_code's half ─────────────────────────────────────────────────────────
# A THIRD ENGINE for grep_code, on the same contract as the ripgrep and Python-walk engines:
# collect rows, and let grep_code assemble every user-facing sentence. It searches a TREE,
# so it has two properties the other two do not:
#   * it cannot report a file count — `git grep` has no such output. Same position ripgrep is
#     in, and `_search_facts` already has the wording for it: claim coverage, never a count.
#   * it never follows symlinks — measured, not assumed: a committed
#     `link.txt -> /etc/passwd` yields no match for `passwd`. So the engine note
#     `_search_facts` appends is true here as well.
# It also searches whatever is COMMITTED, with none of the walk's `_EXCLUDED_DIRS` pruning —
# on a normal repo `node_modules/` is not in the tree at all, and if a project did commit it,
# hiding it would be the filter lying about scope again.

#: Perl first, POSIX second. Python's `re` dialect is closest to PCRE, so `-P` gives the
#: highest chance that the pattern the model wrote means here what it means in the other two
#: engines; `-E` covers a git built without PCRE. A pattern BOTH refuse returns None, and
#: grep_code turns that into a stated refusal — never a silent fall-back to the working tree,
#: which is the bug this whole module exists for.
_GREP_DIALECTS = ('-P', '-E')

ENGINE_NAME = 'git grep'


def grep_collect(scope, pattern, pathspec, budget, max_results, keep=None):
    """Search the ref. Returns `(rows, timed_out, engine_died)` or None if no dialect ran.

    `rows` are `(relative_path, line_number, line_text)`. `keep(path)` filters rows as they
    stream — the extension filter is applied THERE, by grep_code's own `_matches_extension`,
    so a `.d.ts` means on a branch exactly what it means in a checkout, and the match cap
    counts kept rows rather than raw ones.
    """
    for dialect in refscope._GREP_DIALECTS:
        out = refscope._grep_once(scope, pattern, pathspec, budget, max_results, keep, dialect)
        if out is not None:
            return out
    return None


def _grep_once(scope, pattern, pathspec, budget, max_results, keep, dialect):
    args = ['grep', '--no-color', '-I', '-n', '-z', dialect, '-e', pattern, scope.read_ref]
    if pathspec:
        args += ['--', pathspec]
    try:
        proc = subprocess.Popen(
            refscope._git_argv(scope.repo_path, args),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            env=refscope._git_env(),
        )
    except (OSError, subprocess.SubprocessError):
        return None

    killed = threading.Event()

    def _kill():
        killed.set()
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass

    def _drain_stderr():
        # Its own thread for the reason _rg_collect's is: a stderr pipe filling up (a repo
        # git complains about once per object) deadlocks the stdout loop, and a deadlock
        # here is a chat turn that never returns.
        try:
            for _ in proc.stderr:
                pass
        except Exception:  # noqa: BLE001
            pass

    rows = []
    timed_out = False
    prefix = (scope.read_ref + ':').encode('utf-8')
    deadline = time.monotonic() + budget
    timer = threading.Timer(budget, _kill)
    timer.daemon = True
    drainer = threading.Thread(target=_drain_stderr, daemon=True)
    try:
        timer.start()
        drainer.start()
        for raw in proc.stdout:
            row = refscope._parse_row(raw, prefix)
            if row is None:
                continue
            if time.monotonic() > deadline:
                timed_out = True
                _kill()
                break
            if keep is not None and not keep(row[0]):
                continue
            rows.append(row)
            if len(rows) >= max_results:
                _kill()
                break
        proc.wait()
    except Exception:  # noqa: BLE001 — no engine failure may escape grep_code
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

    if killed.is_set() and not timed_out and len(rows) < max_results:
        # The Timer killed a search that was running without producing output: the budget
        # elapsed with no row in flight to check the deadline against.
        timed_out = True
    if proc.returncode not in (0, 1) and not rows and not killed.is_set():
        # exit >=2 with nothing collected: a dialect git refused, or a bad invocation.
        # NOTHING was searched, so this is not an answer about the branch — the caller
        # tries the next dialect, and if that fails too it says so out loud.
        return None
    # A GREP THAT EMITTED ROWS AND THEN DIED IS NOT A COMPLETE SEARCH. The third value
    # was hard-coded False, so the branch above (which requires `not rows`) was the only
    # thing that could ever report an engine failure — a git that produced matches and
    # then fell over mid-tree came back as a clean, fully-covered scan. tools.py turns
    # that into `covered = True` and words the answer as a complete search of the branch:
    # the false-coverage claim FB-33/R135 exists to forbid. Timer and cap exits are
    # reported separately; this is the third exit and it was silent (PR #451).
    engine_died = proc.returncode not in (0, 1) and not killed.is_set()
    return rows, timed_out, engine_died


def _parse_row(raw, prefix):
    """One `-z` record: `<ref>:<path>\\0<lineno>\\0<line>\\n` → `(path, lineno, line)`.

    `-z` and not the default `:`-joined form because a path may contain a colon, and a match
    line certainly may — parsing on the separator would silently mangle the very lines the
    model is about to reason about.
    """
    if not raw.startswith(prefix):
        return None
    body = raw[len(prefix) :]
    parts = body.split(b'\0', 2)
    if len(parts) != 3:
        return None
    path, lineno, line = parts
    try:
        number = int(lineno)
    except ValueError:
        return None
    return (
        path.decode('utf-8', 'replace'),
        number,
        line.rstrip(b'\r\n').decode('utf-8', 'replace'),
    )
