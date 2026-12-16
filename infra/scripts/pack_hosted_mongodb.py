#!/usr/bin/env python3
"""The MongoDB MCP server the desktop app downloads on its first MongoDB connection.

`npm ci --omit=optional --ignore-scripts` of infra/hosted/mongodb, the tree the cloud image
installs: pure JS, so one file serves every platform. Packed so that the same lockfile gives
the same bytes on any machine (sorted names, no times or owners, two modes, gzip with no name
or time), which is what lets MONGODB_MCP_SHA256 in cli_versions.env be taken on a laptop and
checked again by release.sh before it publishes the file at <feed>/hosted/<name>.

    python3 infra/scripts/pack_hosted_mongodb.py OUT_DIR           # prints path and sha256
    python3 infra/scripts/pack_hosted_mongodb.py OUT_DIR --check   # refuses another sha256

A MONGODB_MCP_VERSION bump re-runs it and re-takes the sha256 (and lib/hosted.js's copy).
"""

import argparse
import gzip
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / 'infra/hosted/mongodb'
PINS_FILE = ROOT / 'infra/scripts/cli_versions.env'
# npm's own bookkeeping, not the server: shims differ per platform, the hidden lockfile per npm.
SKIP = {'.bin', '.package-lock.json'}


def pins():
    return dict(re.findall(r'^([A-Z0-9_]+)="([^"]*)"$', PINS_FILE.read_text(), re.M))


def tarball_name(version):
    return f'mongodb-mcp-server-{version}.tgz'


def install(dest):
    for name in ('package.json', 'package-lock.json'):
        shutil.copyfile(SOURCE / name, dest / name)
    npm = shutil.which('npm') or 'npm'
    subprocess.run(
        [npm, 'ci', '--omit=optional', '--ignore-scripts', '--no-audit', '--no-fund'],
        cwd=dest,
        check=True,
        stdout=subprocess.DEVNULL,
    )


def _entries(root):
    """(archive name, path) for package.json, package-lock.json and node_modules, sorted."""
    out = [(name, root / name) for name in ('package.json', 'package-lock.json')]
    for dirpath, dirnames, filenames in os.walk(root / 'node_modules'):
        dirnames[:] = [d for d in dirnames if d not in SKIP]
        for name in dirnames + [f for f in filenames if f not in SKIP]:
            path = Path(dirpath) / name
            out.append((path.relative_to(root).as_posix(), path))
    return sorted(out)


def pack(root, out):
    """Write `root`'s tree to `out` as a reproducible .tgz; return its sha256."""
    with (
        open(out, 'wb') as fh,
        gzip.GzipFile(filename='', mode='wb', fileobj=fh, mtime=0) as gz,
        tarfile.open(fileobj=gz, mode='w', format=tarfile.GNU_FORMAT) as tar,
    ):
        for name, path in _entries(root):
            if path.is_symlink():
                raise SystemExit(
                    f'pack_hosted_mongodb: {name} is a symlink; nothing here expects one'
                )
            info = tarfile.TarInfo(name)
            info.mtime = 0
            info.uname = info.gname = ''
            if path.is_dir():
                info.type, info.mode = tarfile.DIRTYPE, 0o755
                tar.addfile(info)
                continue
            data = path.read_bytes()
            info.size = len(data)
            info.mode = 0o755 if os.stat(path).st_mode & 0o111 else 0o644
            tar.addfile(info, io.BytesIO(data))
    return hashlib.sha256(Path(out).read_bytes()).hexdigest()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('out_dir', type=Path)
    ap.add_argument('--check', action='store_true', help='exit 1 unless the sha256 is the pin')
    args = ap.parse_args(argv)
    p = pins()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    out = args.out_dir / tarball_name(p['MONGODB_MCP_VERSION'])
    with tempfile.TemporaryDirectory() as tmp:
        install(Path(tmp))
        sha = pack(Path(tmp), out)
    print(out)
    print(sha)
    if args.check and sha != p['MONGODB_MCP_SHA256']:
        out.unlink()
        print(
            f'pack_hosted_mongodb: built {sha}, cli_versions.env pins {p["MONGODB_MCP_SHA256"]}',
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
