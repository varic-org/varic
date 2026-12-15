"""Pin a release for get.varic.ai, or render a pinned install.sh without the worker (R679).

    python3 infra/get-varic/pin.py pin 0.2.48 --commit SHA   # digests + this checkout's installer
    python3 infra/get-varic/pin.py pin 0.2.48 --commit SHA --repo-suffix SUFFIX
                                          # images from ghcr.io/varic-org/<name>SUFFIX
    python3 infra/get-varic/pin.py release 0.2.48 --from 0.2.48-uat.3 --commit SHA
                                          # 0.2.48 = that build's commit, on varic's 0.2.48 images
    python3 infra/get-varic/pin.py promote 0.2.48            # `latest` (get.varic.ai/) → 0.2.48
    python3 infra/get-varic/pin.py seed-from-live            # once: the old worker's record → KV
    python3 infra/get-varic/pin.py render --out /tmp/install.sh [--version 0.2.48]

The record lives in the worker's KV namespace (binding RELEASES, wrangler.jsonc), never in the
deployed bundle, so a worker deploy changes no release. Keys:

    latest               the version get.varic.ai/ serves (the one production runs)
    release/<version>    {"images": {...}, "commit": "<sha>"}
    installer/<version>  install.sh rendered for <version> from <commit>

`pin` STAGES a release: it writes the version's installer, rendered from the checkout it runs in
(release.yml checks out the commit it releases), then its record — once; a version already
pinned is refused unless --republish. `latest` does not move — uat runs it first. `promote`
moves `latest` to a pinned version when production gets it: self-hosters only ever get what
production runs. Every KV call is `wrangler kv` (WRANGLER, default `wrangler`) run in this
directory with CLOUDFLARE_API_TOKEN / CLOUDFLARE_ACCOUNT_ID from the environment.

`pin` records every image the compose file runs (varic's three at <version>, from
ghcr.io/varic-org/<name><repo-suffix>; postgres, redis and searxng at the compose file's tags): the index digest, and per architecture the image ids docker may
show for it (config digest, manifest digest) plus the hash of its layer diff ids. install.sh
checks those last two when a `docker load`ed image has lost its registry digest. Needs
`docker buildx` and, while the varic images are private, a `docker login ghcr.io`. `render`
is the same substitution from the live /releases.json, for a test box served by hand.
"""

import argparse
import hashlib
import json
import os
import pathlib
import re
import shlex
import subprocess
import tempfile
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
INSTALL = HERE.parent / 'selfhost' / 'install.sh'
MARK = '# @@VARIC_RELEASE@@'
VARIC = ('varic-backend', 'varic-renderer', 'varic-web')
ARCHES = ('amd64', 'arm64')
# x.y.z, or a uat build of it: x.y.z-uat.N (release.yml numbers them; production ships x.y.z).
VERSION = re.compile(r'\d+\.\d+\.\d+(-uat\.\d+)?')
RELEASED = re.compile(r'\d+\.\d+\.\d+')
GET = os.environ.get('VARIC_GET_URL', 'https://get.varic.ai')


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


def _kv(*args):
    if 'REPLACE_WITH_' in (HERE / 'wrangler.jsonc').read_text():
        raise SystemExit('wrangler.jsonc names no RELEASES KV namespace yet (docs/RUNNER_SETUP.md)')
    cmd = [*shlex.split(os.environ.get('WRANGLER', 'wrangler')), 'kv', 'key', *args]
    cmd += ['--binding', 'RELEASES', '--remote']
    return subprocess.run(cmd, cwd=HERE, check=True, capture_output=True, text=True).stdout


def kv_keys(prefix=''):
    return [k['name'] for k in json.loads(_kv('list', *(['--prefix', prefix] if prefix else [])))]


def kv_put(key, value):
    with tempfile.NamedTemporaryFile('w', suffix='.kv', delete=False) as fh:
        fh.write(value)
    try:
        _kv('put', key, '--path', fh.name)
    finally:
        os.unlink(fh.name)


def _fetch(url):
    # Cloudflare's bot check answers Python's default User-Agent with 403.
    req = urllib.request.Request(url, headers={'User-Agent': 'varic-pin'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode()


def _version(v, shape=VERSION):
    if not shape.fullmatch(v):
        raise SystemExit(f"'{v}' is not a version ({shape.pattern})")
    return v


def pin(version, commit, republish=False, suffix=''):
    _version(version)
    if f'release/{version}' in kv_keys(f'release/{version}') and not republish:
        raise SystemExit(f'{version} is already pinned: a pinned release is never rewritten')
    images = {n: (f'ghcr.io/varic-org/{n}{suffix}', version) for n in VARIC}
    images.update(third_party())
    release = {}
    for n, (repo, tag) in images.items():
        release[n] = pin_image(repo, tag)
        print(f'{n:15} {repo}:{tag} {release[n]["digest"]}')
    kv_put(f'installer/{version}', render(INSTALL.read_text(), version, release))
    kv_put(f'release/{version}', json.dumps({'images': release, 'commit': commit}))
    print(f'pinned {version} at {commit} (staged; latest unmoved)')


def _builds_of(version, build):
    _version(version, RELEASED)
    _version(build)
    if not build.startswith(f'{version}-uat.'):
        raise SystemExit(f'{build} is not a uat build of {version}')


def release(version, build, commit, republish=False):
    """Production's x.y.z = the uat build it ships: that build's commit and x.y.z's installer,
    rendered from this checkout (the build's tag), on varic's own x.y.z images (pinned here,
    by digest) and the build's third-party pins. KV only; `latest` unmoved."""
    _builds_of(version, build)
    if f'release/{version}' in kv_keys(f'release/{version}') and not republish:
        raise SystemExit(f'{version} is already released: a released version is never rewritten')
    record = _record(build)
    if record.get('commit') != commit:
        raise SystemExit(f'{build} was pinned from {record.get("commit")}, not {commit}')
    images = {n: dict(img) for n, img in record['images'].items() if n not in VARIC}
    for n in VARIC:
        images[n] = pin_image(f'ghcr.io/varic-org/{n}', version)
        print(f'{n:15} ghcr.io/varic-org/{n}:{version} {images[n]["digest"]}')
    kv_put(f'installer/{version}', render(INSTALL.read_text(), version, images))
    kv_put(f'release/{version}', json.dumps({'images': images, 'commit': commit, 'build': build}))
    print(f'released {version} = {build} at {commit} (latest unmoved)')


def _record(version):
    if f'release/{version}' not in kv_keys(f'release/{version}'):
        raise SystemExit(f'{version} is not pinned: a uat release pins it first')
    return json.loads(_kv('get', f'release/{version}'))


def promote(version):
    keys = kv_keys()
    if f'release/{version}' not in keys or f'installer/{version}' not in keys:
        raise SystemExit(f'{version} is not pinned: a uat release pins it first')
    kv_put('latest', version)
    print(f'latest = {version}')


def seed_from_live(get, fetch=_fetch):
    """Once, when KV replaces the bundled record: every live version, served bytes unchanged."""
    if kv_keys():
        raise SystemExit('the KV namespace is not empty: it is already the record')
    live = json.loads(fetch(f'{get.rstrip("/")}/releases.json'))
    installers = {}
    for version in live['releases']:
        text = fetch(f'{get.rstrip("/")}/v/{version}')
        if f"VARIC_VERSION='{version}'" not in text.splitlines():
            raise SystemExit(f'{get}/v/{version} does not serve the {version} installer')
        installers[version] = text
    for version, text in installers.items():
        commit = live.get('commits', {}).get(version)
        kv_put(f'installer/{version}', text)
        kv_put(
            f'release/{version}',
            json.dumps({'images': live['releases'][version], 'commit': commit}),
        )
    if live.get('latest'):
        kv_put('latest', live['latest'])
    print(f'seeded {len(installers)} versions; latest = {live.get("latest") or "unset"}')


def main():
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest='cmd', required=True)
    pp = sub.add_parser('pin')
    pp.add_argument('version')
    pp.add_argument('--commit', required=True)
    pp.add_argument('--republish', action='store_true')
    pp.add_argument('--repo-suffix', dest='suffix', default='')
    rp = sub.add_parser('release')
    rp.add_argument('version')
    rp.add_argument('--from', dest='build', required=True)
    rp.add_argument('--commit', required=True)
    rp.add_argument('--republish', action='store_true')
    sub.add_parser('promote').add_argument('version')
    sub.add_parser('seed-from-live').add_argument('--get', default=GET)
    r = sub.add_parser('render')
    r.add_argument('--version', default='')
    r.add_argument('--get', default=GET)
    r.add_argument('--out', required=True)
    a = p.parse_args()
    if a.cmd == 'pin':
        return pin(a.version, a.commit, a.republish, a.suffix)
    if a.cmd == 'release':
        return release(a.version, a.build, a.commit, a.republish)
    if a.cmd == 'promote':
        return promote(_version(a.version, RELEASED))
    if a.cmd == 'seed-from-live':
        return seed_from_live(a.get)
    data = json.loads(_fetch(f'{a.get.rstrip("/")}/releases.json'))
    version = a.version or data['latest']
    if version not in data['releases']:
        raise SystemExit(f'{version or "(no latest)"} is not pinned at {a.get}: pin it first')
    out = pathlib.Path(a.out)
    out.write_text(render(INSTALL.read_text(), version, data['releases'][version]))
    out.chmod(0o755)
    print(f'wrote {out} for {version}')


if __name__ == '__main__':
    main()
