"""A fake `mise` for the runtime tests: records every call's argv, env and cwd, and installs
by making the folders and a smoke binary a real install would. Never touches the network.

`make(dir)` writes it and returns `(path, log)`; `calls(log)` reads what it was asked.
Behaviour is steered by files beside it: `versions.json` ({tool: [prebuilt...]}, and
`<tool>:compile` for the compile pass), `fail.json` ([`tool@version`] that fail to install),
`nosmoke.json` (installs whose binary will not run), `nocgo.json` (Gos whose cgo builds do
not load: macOS 26's "missing LC_UUID").
"""

from __future__ import annotations

import json
import os
import sys
from unittest import mock

from setup_engine import runtime_install

SCRIPT = r"""#!{python}
import json, os, sys
here = {here!r}
with open(os.path.join(here, 'calls.jsonl'), 'a') as fh:
    fh.write(json.dumps({{'argv': sys.argv[1:], 'env': dict(os.environ), 'cwd': os.getcwd()}}) + '\n')
def load(name, default):
    try:
        with open(os.path.join(here, name)) as fh:
            return json.load(fh)
    except OSError:
        return default
verb, rest = sys.argv[1], sys.argv[2:]
data = os.environ['MISE_DATA_DIR']
if verb == 'ls-remote':
    tool = rest[0].split(':', 1)[1].split('/')[-1]
    for v in load('versions.json', {{}}).get(tool, []):
        print(v)
    sys.exit(0)
spec = rest[-1]
backend, _, tv = spec.partition(':')
tool, _, version = tv.partition('@')
tool = tool.split('/')[-1]
if verb == 'install':
    if f'{{tool}}@{{version}}' in load('fail.json', []):
        print(f'mise ERROR no precompiled {{tool}} found for {{spec}}', file=sys.stderr)
        print('mise ERROR Version: 2026.12.5', file=sys.stderr)
        sys.exit(1)
    smoke = {{'python': 'python3', 'node': 'node', 'go': 'go', 'java': 'java', 'ruby': 'ruby',
              'rust': 'rustc', 'maven': 'mvn', 'gradle': 'gradle'}}[tool]
    smoke = 'python' if tool == 'python' and version.startswith('2.') else smoke
    if tool == 'rust':
        bindir = os.path.join(os.environ['MISE_RUSTUP_HOME'], 'toolchains', f'{{version}}-aarch64-apple-darwin', 'bin')
    else:
        bindir = os.path.join(data, 'installs', tool, version, 'bin')
    os.makedirs(bindir, exist_ok=True)
    rc = 1 if f'{{tool}}@{{version}}' in load('nosmoke.json', []) else 0
    with open(os.path.join(bindir, smoke), 'w') as fh:
        fh.write(f'#!/bin/sh\necho "$@" >> "$0.args"\necho "{{tool}} {{version}}"\nexit {{rc}}\n')
    if tool == 'go':  # `go build -o OUT` writes a program; a nocgo Go's cgo build will not load
        with open(os.path.join(here, 'go.sh')) as src, open(os.path.join(bindir, 'go'), 'w') as fh:
            bad = '1' if f'go@{{version}}' in load('nocgo.json', []) else '0'
            fh.write(src.read().replace('@BAD@', bad).replace('@VERSION@', version))
    os.chmod(os.path.join(bindir, smoke), 0o755)
    sys.exit(0)
if verb == 'where':
    print(os.path.join(data, 'installs', tool, version))
    sys.exit(0)
sys.exit(2)
"""


GO_SH = r"""#!/bin/sh
echo "$@" >> "$0.args"
if [ "$1" = build ]; then
  if [ "$CGO_ENABLED" != 0 ] && [ @BAD@ = 1 ]; then
    printf '#!/bin/sh\necho "dyld: missing LC_UUID load command" >&2\nexit 134\n' > "$3"
  else
    printf '#!/bin/sh\necho varic-ok\n' > "$3"
  fi
  chmod +x "$3"; exit 0
fi
echo "go version go@VERSION@"
"""


def make(folder: str, *, versions=None, fail=(), nosmoke=(), nocgo=()) -> tuple[str, str]:
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, 'mise')
    with open(path, 'w') as fh:
        fh.write(SCRIPT.format(python=sys.executable, here=folder))
    os.chmod(path, 0o755)
    with open(os.path.join(folder, 'go.sh'), 'w') as fh:
        fh.write(GO_SH)
    for name, value in (('versions.json', versions or {}), ('fail.json', list(fail)),
                        ('nosmoke.json', list(nosmoke)), ('nocgo.json', list(nocgo))):  # fmt: skip
        with open(os.path.join(folder, name), 'w') as fh:
            json.dump(value, fh)
    return path, os.path.join(folder, 'calls.jsonl')


def calls(log: str) -> list:
    try:
        with open(log) as fh:
            return [json.loads(line) for line in fh]
    except OSError:
        return []


def pinned(path: str):
    """The fake taken as the pinned binary for this platform (the strict check stays on)."""
    runtime_install._CHECKED.clear()
    plat = runtime_install._platform()
    return mock.patch.dict(runtime_install.MISE_SHA256, {plat: runtime_install.sha256_of(path)})


def fresh() -> None:
    """Forget every per-process cache, so each test lists and probes again."""
    runtime_install._CHECKED.clear()
    runtime_install._REMOTE.clear()
    runtime_install._IMAGE.clear()
