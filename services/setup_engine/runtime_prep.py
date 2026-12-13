"""The pre-step: the runtimes this repository declares, on the PATH before the agent's first turn.

Detection is `setup_core.runtimes` (pure, reads files, runs nothing). Here each declared runtime
is resolved against what the plane already has (the cage image's, the person's PATH), the store,
and finally an install -- exact prebuilt, the newest prebuilt patch of the same minor, then a
compile (Python and Ruby only). Anything else is a RuntimeStop: the run ends naming the language,
the version, the file and why, and the agent never starts. On the laptop one question lists what
is to be installed first (`consent`, the inbox's own card); a box never asks.

Prep-only harness, no model calls (Lane C's `prep`):
    python -m setup_engine.runtime_prep --plane native --store DIR [--mise BIN] <repo>
    python -m setup_engine.runtime_prep --plane cage --store DIR --image node:22 --runtime docker \
        --mise <linux mise> <repo>
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import logging
import os
import subprocess
import sys
from dataclasses import dataclass, field

from setup_core import flag, runtimes, runtimes_deploy
from setup_core import runtimes_deploy_policy as deploy_policy
from setup_core.runtimes import SIZE_MB, Need, Resolved, RuntimeStop
from setup_engine import cage_net, container, runtime_fill
from setup_engine.runtime_install import COMPILES, Installer, StoreConfig
from setup_engine.runtime_store import NATIVE

log = logging.getLogger(__name__)
#: How many prebuilt candidates are tried before a compile or a stop.
TRIES = 3
INSTALL_S = 1800
NOT_CONFIGURED = (
    'Varic cannot install runtimes on this machine (not configured), so only what is already '
    'on the PATH is there. If the project needs a runtime or version that is not, stop and '
    'name it in `blocked_by`.'
)
#: The repository's own image is musl (Alpine): Varic's runtime builds link glibc.
NO_GLIBC = (
    "This repository's own image is not glibc-based (Alpine's musl), and the runtimes Varic "
    'installs need glibc, so only what the image itself has is there. If the project needs a '
    'runtime or version it lacks, stop and name it in `blocked_by`.'
)
#: Caches the cage keeps under its own HOME tmpfs (they used it already).
CAGE_HOME = '/tmp/home'


@dataclass
class Prepared:
    resolved: list = field(default_factory=list)
    path_prefix: list = field(default_factory=list)
    env: dict = field(default_factory=dict)
    mounts: list = field(default_factory=list)
    store: str = ''
    facts: str = ''
    record: dict = field(default_factory=dict)
    installer: Installer | None = field(default=None, repr=False)

    def release(self) -> None:
        if self.installer is not None:
            self.installer.release()


def _plan(installer: Installer, need: Need, prior: str) -> list:
    """[(version, compile)] in the order to try them (plan §1.5)."""
    available = installer.available(need.lang, need)
    listed = set(available)
    # Rust channels and Java's `temurin-17.0.13` resolve inside mise; the rest must be listed
    # prebuilt, or the try is a wasted slot before the compile.
    tries = [v for v in runtimes.candidates(need, available, prior=prior)
             if v in listed or need.lang in ('rust', 'java')]  # fmt: skip
    plan = [(v, False) for v in tries[:TRIES]]
    if need.lang in COMPILES and need.kind == 'exact' and need.spec not in listed:
        plan.append((need.spec, True))
    if not plan:
        raise RuntimeStop(
            f'This project asks for {runtimes.LABELS[need.lang]} {need.spec or "(any)"} '
            f'(`{need.source}`), and there is no build of it Varic can install here. Varic '
            'stops here rather than let setup improvise one.'
        )
    return plan


def _offline_hit(installer: Installer, need: Need, prior: str) -> Resolved | None:
    """The exact pin, or last run's version, already in the store: no network asked at all."""
    for version in (prior, need.spec if need.kind == 'exact' else ''):
        if version and runtimes.satisfied_by(need, version):
            hit = installer.lookup(need.lang, version)
            if hit is not None:
                return dataclasses.replace(hit, asked=need.spec, source=need.source)
    return None


def _stop(need: Need, why: str, native: bool) -> RuntimeStop:
    name = runtimes.LABELS[need.lang]
    text = (f'This project asks for {name} {need.spec} (`{need.source}`). {why} Varic stops here '
            f'rather than let setup improvise a {name}.')  # fmt: skip
    if native:
        major = need.spec.split('.')[0] if need.spec else ''
        text += (f' If you have {name} {".".join(need.spec.split(".")[:2]) or major} installed '
                 'yourself, put it on your PATH and set up again; Varic will use it.')  # fmt: skip
    return RuntimeStop(text)


def _clt() -> bool:
    try:
        return (
            subprocess.run(['xcode-select', '-p'], capture_output=True, timeout=30).returncode == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


def _install(installer: Installer, need: Need, plan: list) -> Resolved:
    native = installer.cfg.plane == 'native'
    why = ''
    for version, compile_ in plan:
        if compile_ and native and sys.platform == 'darwin' and not _clt():
            raise _stop(need, f'There is no prebuilt {need.spec} here, and building it needs '
                        "Apple's Command Line Tools: run `xcode-select --install`, then set up "
                        'again.', native)  # fmt: skip
        try:
            got = installer.ensure(need.lang, version, compile_ok=compile_, extras=need.extras,
                                   timeout_s=INSTALL_S)  # fmt: skip
        except RuntimeStop as exc:
            if exc.whole:
                raise
            why = exc.sentence
            continue
        except Exception as exc:  # noqa: BLE001 -- any crash is a stop that names the runtime
            log.exception('installing %s %s', need.lang, version)
            why = f'Varic could not install {need.lang}@{version}: {type(exc).__name__}: {exc}'
            continue
        # The facts block says a nearest-patch substitution itself (`runtimes._line`), and
        # need.note rides the Need, so a Resolved carries no note of its own here.
        return dataclasses.replace(got, asked=need.spec, source=need.source)
    raise _stop(need, why or 'Varic could not install it.', native)


def _plane_env(plane: str, r: Resolved) -> tuple[dict, list]:
    """Where a store runtime's own caches go: the cage's HOME tmpfs, the laptop's ~/.cache."""
    base = CAGE_HOME if plane == 'cage' else os.path.join(os.path.expanduser('~'), '.cache')
    pre = '' if plane == 'cage' else 'varic-'
    env, path = {}, []
    if r.lang == 'rust':
        env['CARGO_HOME'] = f'{base}/{"." if plane == "cage" else pre}cargo'
    elif r.lang == 'go':
        env['GOPATH'] = f'{base}/{pre}go'
    elif r.lang == 'ruby':
        gems = f'{base}/{".gem" if plane == "cage" else pre + "gems"}/{r.version}'
        env['GEM_HOME'] = gems
        path.append(f'{gems}/bin')
    return env, path


def prepare(root: str, *, installer: Installer | None, consent=None, emit=None,
            prior: dict | None = None, deploy=None, provided=frozenset(), unavailable=NOT_CONFIGURED) -> Prepared | None:  # fmt: skip
    """None: the laptop's question is still open (pause). RuntimeStop: the named stop.
    `deploy`: the repository's deploy evidence (`runtimes_deploy.gather`), read when not given;
    where production disagrees with a version file, production wins (`runtimes_deploy_policy`).
    `provided`: languages the repository's own image carries, used as it has them;
    `unavailable`: what the agent is told when there is no installer."""
    ev = runtimes_deploy.gather(root) if deploy is None else deploy
    needs = deploy_policy.apply(runtimes.detect(root), ev)
    left = [n for n in needs if n.lang not in provided]
    if not needs or (installer is None and not left):
        return Prepared()
    if installer is None:
        return Prepared(facts=f'{runtimes.facts_block([], left)}\n{unavailable}')
    prior = prior or {}
    resolved, pending = [], []
    need = needs[0]
    try:
        for need in needs:
            have = installer.image_has(need)
            if have is not None and (
                need.lang in provided or runtimes.satisfied_by(need, have.version)
            ):
                resolved.append(have)
                continue
            hit = _offline_hit(installer, need, str(prior.get(need.lang) or ''))
            if hit is not None:
                resolved.append(hit)
                continue
            plan = _plan(installer, need, str(prior.get(need.lang) or ''))
            hit = installer.lookup(need.lang, plan[0][0])
            if hit is not None:
                resolved.append(dataclasses.replace(hit, asked=need.spec, source=need.source))
                continue
            pending.append((need, plan))
        if pending and consent is not None:
            listing = [Resolved(n.lang, p[0][0], n.spec, n.source, 'prebuilt',
                                size_mb=SIZE_MB.get(n.lang, 0)) for n, p in pending]  # fmt: skip
            argv, reason = runtimes.consent(listing, installer.store.root)
            yes = consent(argv, 'ask', reason)
            if yes is None:
                installer.release()
                return None
            if not yes:
                said = ', '.join(f'{runtimes.LABELS[r.lang]} {r.version}, which this project '
                                 f'declares in `{r.source}`' for r in listing)  # fmt: skip
                raise RuntimeStop(f'You said no to installing {said}; setup stops here.')
        label = install_label(pending)
        if pending and emit is not None:  # one row for the batch, said as it runs (F8)
            emit({'event': 'step_started', 'id': label})
        try:
            for need, plan in pending:
                resolved.append(_install(installer, need, plan))
        except BaseException:
            if pending and emit is not None:
                emit({'event': 'step_finished', 'id': label, 'state': 'failed'})
            raise
        if pending and emit is not None:
            emit({'event': 'step_finished', 'id': label, 'state': 'ok'})
    except RuntimeStop:
        installer.release()
        raise
    except Exception as exc:
        installer.release()
        log.exception('runtime prep for %s', need.lang)
        raise _stop(need, f'Varic hit an error preparing it ({type(exc).__name__}: {exc}).',
                    installer.cfg.plane == 'native') from exc  # fmt: skip
    except BaseException:
        installer.release()
        raise
    go = next((r for r in resolved if r.lang == 'go' and ('CGO_ENABLED', '0') in r.env), None)
    if go is not None and _uses_cgo(root):
        installer.release()
        raise RuntimeStop(
            f'Go {go.version} builds cgo programs that do not run here (on macOS 26: "dyld: '
            'missing LC_UUID"), and this project uses cgo (`import "C"`), so a pure-Go build is '
            'no way round it. Raise the `go` line in `go.mod` to a newer Go, or install one '
            'yourself and put it on PATH.',
            whole=True,
        )
    return _assemble(installer, needs, resolved, emit)


def install_label(pending: list) -> str:
    """`Installing Python 3.9.25 and Node 18.20.8 (~190 MB)`: the one row and the live status
    while the batch installs; a compile says how long it can take instead of a size."""
    said = [f'{runtimes.LABELS[n.lang]} {plan[0][0]}' for n, plan in pending]
    names = ', '.join(said[:-1]) + f' and {said[-1]}' if len(said) > 1 else ''.join(said)
    if any(plan[0][1] for _, plan in pending):
        return f'Installing {names} (compiling, can take ~5 min)'
    return f'Installing {names} (~{sum(SIZE_MB.get(n.lang, 0) for n, _ in pending)} MB)'


def _uses_cgo(root: str, limit: int = 5000) -> bool:
    seen = 0
    for here, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in ('.git', 'vendor', 'node_modules', 'testdata')]
        for name in files:
            if not name.endswith('.go'):
                continue
            seen += 1
            if seen > limit:
                return False
            with open(os.path.join(here, name), encoding='utf-8', errors='replace') as fh:
                if 'import "C"' in fh.read(65536):
                    return True
    return False


def _assemble(installer: Installer, needs: list, resolved: list, emit) -> Prepared:
    plane = installer.cfg.plane
    prefix, env, done = [], {}, []
    for r in resolved:
        if r.how in ('machine', 'image') and r.env:  # a Mac JDK off the PATH: its home first
            prefix += list(r.bin_dirs)
            env.update(dict(r.env))
        elif r.how not in ('machine', 'image'):
            more, path = _plane_env(plane, r)
            r = dataclasses.replace(r, env=tuple({**dict(r.env), **more}.items()))
            prefix += [*r.bin_dirs, *path]
            env.update(dict(r.env))
        done.append(r)
    resolved = done
    ours = [r for r in resolved if r.how not in ('machine', 'image')]
    order = {lang: i for i, lang in enumerate(runtimes.LANGS)}
    resolved = sorted(resolved, key=lambda r: order.get(r.lang, 99))
    out = Prepared(
        resolved=resolved,
        path_prefix=list(dict.fromkeys(prefix)),
        env=env,
        mounts=[runtime_fill.runtime_mount(installer.store.dir)]
        if ours and plane == 'cage'
        else [],
        store=installer.store.root if plane == 'native' else '',
        facts=runtimes.facts_block(resolved, needs),
        record=runtimes.record(resolved),
        installer=installer,
    )
    if out.store:
        out.env['VARIC_RUNTIME_STORE'] = out.store
    if emit is not None and resolved:
        emit({'event': 'runtimes', 'runtimes': out.record})
    return out


def as_json(p: Prepared | None) -> dict:
    if p is None:
        return {'pending': True}
    return {
        'resolved': [dataclasses.asdict(r) for r in p.resolved],
        'path_prefix': p.path_prefix, 'env': p.env, 'mounts': p.mounts, 'store': p.store,
        'facts': p.facts, 'record': p.record,
    }  # fmt: skip


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='python -m setup_engine.runtime_prep')
    ap.add_argument('--plane', choices=('native', 'cage'), required=True)
    ap.add_argument('--store', required=True)
    ap.add_argument('--image', default='node:22')
    ap.add_argument('--runtime', default='docker')
    ap.add_argument('--user', default='')
    ap.add_argument('--mise', default=os.environ.get('VARIC_MISE_BIN', ''))
    ap.add_argument('--max-gb', type=int, default=20)
    ap.add_argument('repo')
    a = ap.parse_args(argv)
    store = os.path.abspath(a.store)
    os.makedirs(store, exist_ok=True)
    cage = a.plane == 'cage'
    cfg = StoreConfig(root=store, inner=runtime_fill.STORE if cage else '', mise_bin=a.mise,
                      plane=a.plane, image=a.image if cage else '', runtime_bin=a.runtime,
                      user=a.user, max_gb=a.max_gb)  # fmt: skip
    installer = native_or_cage(cfg)
    try:
        got = prepare(
            a.repo, installer=installer, emit=lambda ev: print(json.dumps(ev), file=sys.stderr)
        )
    except RuntimeStop as exc:
        print(json.dumps({'stop': exc.sentence}, indent=2))
        return 3
    print(json.dumps(as_json(got), indent=2))
    if got is not None:
        got.release()
    return 0


def native_or_cage(cfg: StoreConfig, *, emit=None) -> Installer:
    """The Installer for `cfg`; a native store's `inner` is its own `<root>/native`."""
    if cfg.plane == 'native':
        if not cfg.inner:
            cfg = dataclasses.replace(cfg, inner=os.path.join(cfg.root, NATIVE))
        return Installer(cfg, emit=emit)
    rt = container.Runtime(bin=cfg.runtime_bin)
    return Installer(
        cfg,
        emit=emit,
        network=cage_net.network(rt),
        proxy=flag.proxy(),
        oci_runtime=flag.oci_runtime(),
    )


if __name__ == '__main__':
    sys.exit(main())
