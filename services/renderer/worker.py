"""One render, one process: HTML on stdin, PDF on stdout, then exit.

`server.render_in_child` spawns this fresh for every request and kills its whole process
tree at the wall, so no Chromium, profile or page state survives from one person's
document to the next. It calls `llm_core.browser.render_with_playwright` UNCHANGED — the
function the desktop plane runs in-process — never `render_pdf`: a dispatcher in here could
pick a backend that calls back into this sidecar.

Exit 0 with the PDF, or exit 1 with the reason as the last line on stderr.
"""

import sys

from llm_core.browser import render_with_playwright


def main() -> int:
    html = sys.stdin.buffer.read().decode('utf-8', 'replace')
    try:
        pdf = render_with_playwright(html)
    except Exception as exc:  # noqa: BLE001 — every failure is the server's 422, with a reason
        reason = (str(exc) or type(exc).__name__).strip().splitlines()[0]
        sys.stderr.write(f'\n{reason}\n')
        return 1
    sys.stdout.buffer.write(pdf)
    return 0


if __name__ == '__main__':
    sys.exit(main())
