"""What an install is checked by before it becomes a store entry, kept out of
`runtime_install.py` (the 500-line wall): the builder archive's unpack, Go's build-and-run
smoke, and the plain sentence a compiled runtime's failed load becomes.
"""

from __future__ import annotations

import hashlib
import os
import platform
import re
import shutil
import subprocess
import tarfile
import urllib.request

from setup_core.runtimes import LABELS, Need, Resolved, RuntimeStop, satisfied_by

#: `net` makes a darwin build link through cgo (externally); fmt alone links internally and
#: loads fine, which hid the failure (go1.21.13 on macOS 26.5, measured 2026-12-09).
HELLO_GO = (
    'package main\n\nimport (\n\t"fmt"\n\t"net"\n)\n\n'
    'func main() { _, _ = net.LookupPort("tcp", "http"); fmt.Println("varic-ok") }\n'
)
#: Where macOS keeps installed JDKs; none is on the PATH except through `/usr/bin/java`'s pick
#: of the newest, so a JDK 17 beside a 24 was never seen (F6).
JVM_ROOTS = ('/Library/Java/JavaVirtualMachines', '~/Library/Java/JavaVirtualMachines')
_JAVA_VERSION = re.compile(r'version "(\d+(?:\.\d+){0,2})')
_RUBY_MISSING = re.compile(r'cannot load such file -- ([\w/]+)')
_PY_MISSING = re.compile(r"No module named '?([\w.]+)")


def untar(archive: str, dest: str) -> None:
    """Regular files, folders and links that stay inside `dest`; anything else is a stop.
    Not `filter='data'`: Python 3.10.12 (Ubuntu 22.04) resolves a relative symlink against
    `dest` rather than its own folder, and refuses pyenv's `bin/pyenv -> ../libexec/pyenv`."""
    with tarfile.open(archive) as tar:
        members = tar.getmembers()
        for m in members:
            name = os.path.normpath(m.name)
            link = m.issym() or m.islnk()
            target = os.path.normpath(
                os.path.join(os.path.dirname(name), m.linkname) if m.issym() else m.linkname
            )
            bad = [p for p in (name, target if link else '')
                   if p and (os.path.isabs(p) or p.split(os.sep)[0] == '..')]  # fmt: skip
            if bad or not (m.isfile() or m.isdir() or link):
                raise RuntimeStop(f'{os.path.basename(archive)} holds `{m.name}`, which would '
                                  'land outside its folder, so Varic did not unpack it.')  # fmt: skip
            m.mode &= 0o755
        tar.extractall(dest, members, **(
            {'filter': 'fully_trusted'} if hasattr(tarfile, 'fully_trusted_filter') else {}
        ))  # fmt: skip


def fetch_builder(name: str, url: str, sha: str, build: str) -> str:
    """python-build / ruby-build at its pinned, checksummed release, as a local git repo mise
    clones from: it never fetches its own copy, and "updating" it changes nothing."""
    archive = os.path.join(build, f'{name}.tar.gz')
    with urllib.request.urlopen(url, timeout=120) as resp, open(archive, 'wb') as fh:  # noqa: S310
        shutil.copyfileobj(resp, fh)
    with open(archive, 'rb') as fh:
        if hashlib.sha256(fh.read()).hexdigest() != sha:
            raise RuntimeStop(f'The {name} Varic downloaded is not the pinned one, so it '
                              'was not used. Try again later.')  # fmt: skip
    untar(archive, build)
    repo = os.path.join(build, name)
    os.rename(os.path.join(build, next(n for n in os.listdir(build) if n.startswith(f'{name}-'))),
              repo)  # fmt: skip
    git = ['git', '-c', 'user.name=varic', '-c', 'user.email=varic@localhost', '-C', repo]
    for argv in (['init', '-q'], ['add', '-A'], ['commit', '-q', '-m', name]):
        subprocess.run([*git, *argv], check=True, capture_output=True, timeout=120)
    return repo


def where_said(plane: str) -> str:
    if plane != 'native':
        return 'in the cloud sandbox'
    if platform.system() == 'Darwin':
        major = platform.mac_ver()[0].split('.')[0]
        return f'on this Mac (macOS {major})' if major else 'on this Mac'
    return 'on this machine'


def missing_extension(tool: str, version: str, out: str, plane: str) -> RuntimeStop | None:
    """A compiled runtime that runs but cannot load a module setup needs, said plainly and
    whole -- never its `<internal:…>` frames. None when `out` is not that failure."""
    m = (_RUBY_MISSING if tool == 'ruby' else _PY_MISSING).search(out or '')
    if tool not in ('ruby', 'python') or not m:
        return None
    label, ext = LABELS[tool], m.group(1).lstrip('_')
    hint = ' (e.g. with Homebrew openssl)' if plane == 'native' else ''
    return RuntimeStop(
        f'{label} {version} built without the `{ext}` extension {where_said(plane)}. Install '
        f'{label} {version} yourself{hint} and put it on PATH, or use a newer {label} the '
        'repository allows.',
        whole=True,
    )


def go_hello(exec_, go: str, *, host: str, inner: str, env: dict) -> list:
    """Build AND run a hello binary with the Go just installed (`exec_(argv, env)` runs where
    the fill runs). [] when it runs; [['CGO_ENABLED', '0']] when only a pure-Go build loads
    (macOS 26 refuses an old Go's cgo binaries: "dyld: missing LC_UUID"); else a stop."""
    with open(os.path.join(host, 'hello.go'), 'w', encoding='utf-8') as fh:
        fh.write(HELLO_GO)
    out = f'{inner}/hello'
    base = {**env, 'GOTOOLCHAIN': 'local', 'GOPATH': f'{inner}/gopath',
            'GOCACHE': f'{inner}/gocache', 'GOFLAGS': ''}  # fmt: skip
    why = ''
    for extra in ({}, {'CGO_ENABLED': '0'}):
        try:
            built = exec_([go, 'build', '-o', out, f'{inner}/hello.go'], {**base, **extra})
            ran = exec_([out], base) if built.returncode == 0 else built
        except OSError as exc:
            why = exc.strerror or str(exc)
            continue
        if ran.returncode == 0 and 'varic-ok' in (ran.stdout or ''):
            return [[k, v] for k, v in extra.items()]
        why = ' / '.join((ran.stderr or ran.stdout or '').strip().splitlines()[-2:])[:300]
    raise RuntimeStop(f'a program it builds does not run: {why or "no output"}')


def machine_java(need: Need, run) -> Resolved | None:
    """The newest JDK this Mac already has that satisfies `need`, as a machine runtime with its
    own JAVA_HOME and bin first on the PATH; None when there is none (Varic installs one)."""
    found = []
    for root in JVM_ROOTS:
        root = os.path.expanduser(root)
        for name in sorted(os.listdir(root)) if os.path.isdir(root) else ():
            home = os.path.join(root, name, 'Contents', 'Home')
            java = os.path.join(home, 'bin', 'java')
            if not os.path.isfile(java):
                continue
            try:
                got = run([java, '-version'], capture_output=True, text=True, timeout=30)
            except (OSError, subprocess.SubprocessError):
                continue
            m = _JAVA_VERSION.search(f'{got.stderr or ""}{got.stdout or ""}')
            if got.returncode == 0 and m and satisfied_by(need, m.group(1)):
                found.append((tuple(int(x) for x in m.group(1).split('.')), m.group(1), home))
    if not found:
        return None
    _, version, home = max(found)
    return Resolved('java', version, need.spec, need.source, 'machine',
                    bin_dirs=(f'{home}/bin',), env=(('JAVA_HOME', home),))  # fmt: skip
