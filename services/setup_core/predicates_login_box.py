"""`login_ok` on a box: the whole sign-in, run INSIDE the setup container.

The app listens on the container's localhost, which the box host cannot reach, so the check
cannot run in the box agent's process. This ships `predicates_login` (stdlib only) into the
container as a zip on the command line and runs it there with the container's own `python3`.

The test login is never on a command line: the cage passes the project's variables as bare
`--env NAME`, and the script reads the login from its own environment by name. An image with no
`python3` returns None, and the caller falls back to checking the login page only.
"""

from __future__ import annotations

import base64
import io
import json
import os
import zipfile

MARK = 'VARIC-LOGIN '
FIELDS = (
    'app_url', 'login_url', 'then_url', 'contains', 'signup_url', 'api_login_url',
    'user_env', 'pass_env', 'user_field', 'timeout_s',
)  # fmt: skip
_MODULES = ('predicates_login.py', 'predicates_login_api.py')

#: Runs in the container: argv[1] the zipped modules, argv[2] the predicate's fields.
SCRIPT = (
    """
import base64, json, os, sys, tempfile, types
fd, path = tempfile.mkstemp(suffix='.zip')
os.write(fd, base64.b64decode(sys.argv[1])); os.close(fd)
sys.path.insert(0, path)
from setup_core.predicates_login import login_ok
pred = types.SimpleNamespace(**json.loads(sys.argv[2]))
try:
    got = list(login_ok(pred, dict(os.environ)))
finally:
    os.unlink(path)
print(%r + json.dumps(got))
"""
    % MARK
)


def bundle() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as zf:
        # An empty package: the real `__init__` imports the rest of setup_core.
        zf.writestr('setup_core/__init__.py', '')
        for name in _MODULES:
            zf.write(os.path.join(here, name), f'setup_core/{name}')
    return base64.b64encode(buf.getvalue()).decode('ascii')


def sign_in(pred, run) -> tuple | None:
    """`(passed, detail, partial_why)` from inside the container, or None when it has no
    `python3` to run the check with. `run(argv, timeout_s) -> (exit_code, output)`."""
    fields = {k: getattr(pred, k, None) for k in FIELDS}
    budget = float(fields.get('timeout_s') or 10.0) * 6 + 30
    _, output = run(['python3', '-c', SCRIPT, bundle(), json.dumps(fields)], budget)
    for line in reversed((output or '').splitlines()):
        if line.startswith(MARK):
            try:
                passed, detail, why = json.loads(line[len(MARK) :])
            except (ValueError, TypeError):
                break
            return bool(passed), str(detail), str(why or '')
    return None
