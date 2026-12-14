"""Pin a release for get.varic.ai, or render a pinned install.sh without the worker (R679).

    python3 infra/get-varic/pin.py pin 0.2.48            # digests from the registries → releases.json
    python3 infra/get-varic/pin.py render --out /tmp/install.sh [--version 0.2.48]

`pin` records every image the compose file runs (varic's three at <version>, postgres, redis and
searxng at the compose file's tags): the index digest, and per architecture the image ids docker may
show for it (config digest, manifest digest) plus the hash of its layer diff ids. install.sh
checks those last two when a `docker load`ed image has lost its registry digest. Needs
`docker buildx` and, while the varic images are private, a `docker login ghcr.io`. `render`
is the worker's substitution (worker.js render()), for a test box served by hand.
"""

import argparse
import hashlib
import json
import pathlib
import re
import subprocess

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
INSTALL = HERE.parent / 'selfhost' / 'install.sh'
RELEASES = HERE / 'releases.json'
MARK = '# @@VARIC_RELEASE@@'
VARIC = ('varic-backend', 'varic-renderer', 'varic-web')
ARCHES = ('amd64', 'arm64')


def layers_hash(diff_ids):
    """What install.sh computes from `docker image inspect` for one image: one id per line."""
    return hashlib.sha256(''.join(f'{d}\n' for d in diff_ids).encode()).hexdigest()


def pin_line(name, img):
    extra = []
    for arch, p in img.get('platforms', {}).items():
        extra += [f'{arch}.layers={p["layers"]}', f'{arch}.id={",".join(p["ids"])}']
    return ' '.join([name, img['repo'], img['tag'], img['digest'], *extra])


def render(script, version, release):
    if MARK not in script:
        raise SystemExit(f'{INSTALL} has no {MARK} line')
    pins = '\n'.join(pin_line(n, img) for n, img in release.items())
    return script.replace(MARK, f"VARIC_VERSION='{version}'\nVARIC_PINS='{pins}'", 1)


def _imagetools(ref, *args):
    return subprocess.run(
        ['docker', 'buildx', 'imagetools', 'inspect', ref, *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def third_party():
    """postgres, redis and searxng at the tags docker-compose.prod.yml names: `{key: (repo, tag)}`."""
    text = (ROOT / 'docker-compose.prod.yml').read_text()
    out = {}
    for name, repo in (
        ('postgres', 'postgres'),
        ('redis', 'redis'),
        ('searxng', 'searxng/searxng'),
    ):
        m = re.search(rf'^\s+image: ({re.escape(repo)}):(\S+)$', text, re.M)
        if m is None:
            raise SystemExit(f'docker-compose.prod.yml names no {name} image')
        out[name] = (m.group(1), m.group(2))
    return out


def pin_image(repo, tag):
    index = json.loads(_imagetools(f'{repo}:{tag}', '--raw'))
    digest = json.loads(_imagetools(f'{repo}:{tag}', '--format', '{{json .Manifest}}'))['digest']
    configs = json.loads(_imagetools(f'{repo}@{digest}', '--format', '{{json .Image}}'))
    platforms = {}
    for arch in ARCHES:
        m = next(
            (
                m
                for m in index.get('manifests', [])
                if m.get('platform', {}).get('os') == 'linux'
                and m['platform'].get('architecture') == arch
            ),
            None,
        )
        if m is None:
            raise SystemExit(f'{repo}:{tag} has no linux/{arch} image')
        manifest = json.loads(_imagetools(f'{repo}@{m["digest"]}', '--raw'))
        key = next(k for k in configs if k.startswith(f'linux/{arch}'))
        platforms[arch] = {
            'layers': layers_hash(configs[key]['rootfs']['diff_ids']),
            'ids': [manifest['config']['digest'], m['digest']],
        }
    return {'repo': repo, 'tag': tag, 'digest': digest, 'platforms': platforms}


def pin(version):
    images = {n: (f'ghcr.io/varic-org/{n}', version) for n in VARIC}
    images.update(third_party())
    release = {}
    for n, (repo, tag) in images.items():
        release[n] = pin_image(repo, tag)
        print(f'{n:15} {repo}:{tag} {release[n]["digest"]}')
    data = json.loads(RELEASES.read_text())
    data['releases'][version] = release
    data['latest'] = version
    RELEASES.write_text(json.dumps(data, indent=2) + '\n')
    print(f'wrote {RELEASES} (latest = {version})')


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='cmd', required=True)
    sub.add_parser('pin').add_argument('version')
    r = sub.add_parser('render')
    r.add_argument('--version', default='')
    r.add_argument('--out', required=True)
    a = p.parse_args()
    if a.cmd == 'pin':
        pin(a.version)
        return
    data = json.loads(RELEASES.read_text())
    version = a.version or data['latest']
    if version not in data['releases']:
        raise SystemExit(f'{version or "(no latest)"} is not in {RELEASES}: pin it first')
    out = pathlib.Path(a.out)
    out.write_text(render(INSTALL.read_text(), version, data['releases'][version]))
    out.chmod(0o755)
    print(f'wrote {out} for {version}')


if __name__ == '__main__':
    main()
