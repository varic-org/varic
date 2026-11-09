"""The bounded `os.walk` engine — the guaranteed one.

No binary to probe for and no regex dialect to reject, so it is what answers when
ripgrep is absent (the cloud image ships neither binary) or refuses the pattern. It
is also the only engine that can count what it scanned and what it skipped, which is
why its `_search_facts` wording carries numbers the rg wording cannot.

Every skip is COUNTED and disclosed: an unreadable directory, a symlink pointing out
of the project, a file clipped at the 2 MiB cap. A known gap that is concealed is the
defect R135 exists for.

Re-exported from `tools`; reaches back through `tools_ns.tools`.
"""

import os
from pathlib import Path

from .ns import tools


def _python_collect(compiled, search_root, root, ext_filter, budget):
    """The bounded os.walk engine — the original collector, and the guaranteed
    one: no binary to probe for, no dialect to reject. Returns the six collection
    facts, or a returnable [error] string when the walk itself fails."""
    results: list[str] = []
    timed_out = False
    files_scanned = 0
    skipped_unreadable = 0
    skipped_outside = 0
    clipped_files = 0

    # Use an event + threading.Timer approach so the walk is interruptible on
    # both Unix and Windows (signal.alarm is Unix-only).
    stop_event = tools.threading.Event()

    def _set_timeout():
        stop_event.set()

    def _walk_error(_exc):
        # os.walk swallows unreadable directories by default. A directory we could not
        # read is a KNOWN GAP in the coverage this result claims, and R135's whole point
        # is that a known gap gets disclosed rather than concealed.
        nonlocal skipped_unreadable
        skipped_unreadable += 1

    timer = tools.threading.Timer(budget, _set_timeout)
    timer.daemon = True
    timer.start()

    top_level = os.path.normpath(str(root))
    root_str = str(root)
    try:
        for dirpath, dirnames, filenames in os.walk(search_root, onerror=_walk_error):
            if stop_event.is_set():
                timed_out = True
                break

            # Prune excluded directories in-place so os.walk skips them. build/ and
            # dist/ are pruned ONLY as children of the repo root — at depth they are
            # as likely to be source as output (FB-33 cause 7).
            denied = tools._EXCLUDED_DIRS
            if os.path.normpath(dirpath) == top_level:
                denied = tools._EXCLUDED_DIRS | tools._EXCLUDED_TOP_LEVEL_DIRS
            dirnames[:] = [d for d in dirnames if d not in denied and not tools.is_dotgit(d)]

            for filename in filenames:
                if stop_event.is_set():
                    timed_out = True
                    break

                # Extension filter, then the name-only binary/noise reject. Both are
                # pure string work, and doing them first means fileclass never has to
                # open the file a second time just to sniff it.
                if not tools._matches_extension(filename, ext_filter):
                    continue
                if not tools.should_show_in_tree(filename) or tools.is_dotgit(filename):
                    continue

                filepath = Path(dirpath) / filename

                # CONTAINMENT + file-type gate, before anything opens the file.
                #   * realpath outside the root  → a symlink out of the project;
                #   * not a regular file         → FIFO/socket/device, where open()
                #     can block FOREVER and no deadline in this function can help
                #     (the stop_event is only polled between operations).
                try:
                    real = os.path.realpath(filepath)
                    if real != root_str and not real.startswith(root_str + os.sep):
                        skipped_outside += 1
                        continue
                    # A link INTO git's own directory (`cfg -> .git/config`) is inside the
                    # root and is still not the project's code.
                    if any(tools.is_dotgit(part) for part in real[len(root_str) :].split(os.sep)):
                        continue
                    if not filepath.is_file():
                        continue
                    size = filepath.stat().st_size
                except OSError:
                    skipped_unreadable += 1
                    continue

                # Search the file, bounded in bytes as well as in time. Read BINARY and
                # decode after: `size` is bytes, and a text-mode read(N) counts
                # CHARACTERS, so a 3 MiB UTF-8 CJK file was read in full and then
                # disclosed as clipped. A disclosure that fires when nothing was
                # dropped teaches the model to discount all of them.
                try:
                    with open(filepath, 'rb') as fh:
                        raw = fh.read(tools._GREP_MAX_FILE_BYTES)
                except OSError:
                    skipped_unreadable += 1
                    continue

                # Binary sniff on what was ALREADY read — the same NUL heuristic (and now
                # the same bytes) fileclass uses, without a second open().
                if b'\x00' in raw[: tools._BINARY_SNIFF_BYTES]:
                    continue

                chunk = raw.decode('utf-8', errors='replace')
                files_scanned += 1
                if size > tools._GREP_MAX_FILE_BYTES:
                    clipped_files += 1

                rel = os.path.relpath(str(filepath), root_str)
                for lineno, line in enumerate(chunk.splitlines(), start=1):
                    if stop_event.is_set():
                        timed_out = True
                        break
                    if compiled.search(line):
                        results.append(
                            f'{tools._safe_rel(rel)}:{lineno}: {tools._defang_markers(line.rstrip())}'
                        )
                        if len(results) >= tools._GREP_MAX_RESULTS:
                            break
                if len(results) >= tools._GREP_MAX_RESULTS:
                    break

            if len(results) >= tools._GREP_MAX_RESULTS:
                break
    except Exception as exc:  # noqa: BLE001 — a search may not take the turn down with it
        timer.cancel()
        stop_event.set()
        return (
            f'[error] The search failed after scanning {files_scanned} file(s): '
            f'{type(exc).__name__}: {exc}. This is a tool failure, not a statement '
            f'about the repository.'
        )
    finally:
        timer.cancel()
        stop_event.set()  # ensure timer thread exits promptly

    return (results, timed_out, files_scanned, skipped_unreadable, skipped_outside, clipped_files)
