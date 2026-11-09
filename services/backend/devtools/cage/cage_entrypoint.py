"""In-cage entrypoint (docs/CAGE_DESIGN.md §1.1, §2.3). Runs INSIDE the container as
`python -m devtools.cage.cage_entrypoint --phase {install|capture}`.

The cage is TWO container invocations sharing a per-boot WORK volume (§2.3):

  PHASE install  — network: proxy-only netns (egress to the allowlist proxy). Copies the
    READ-ONLY /checkout onto the WRITABLE /work volume, seeds the warmed npm cache, runs
    detect + `npm|yarn|pnpm install` into /work/app/node_modules, writes /out/install.json,
    exits. The running installer can reach ONLY the proxy; the netns has no default route.

  PHASE run      — network: the SAME proxy-only netns as install (decided 2026-09-16; NOT
    `none`). A setup plan installs dependencies, and an install with no route is not a
    constrained setup, it is a broken one. Takes a plan as data, runs it with the SHARED
    executor from `setup_core`, and appends one JSON object per event to /out/events.jsonl
    which the host tails. No screens, no Playwright, no model: the plan arrives already
    made.

  PHASE render   — network: the isolated netns (no route, no DNS). Renders ONE HTML file
    a MODEL wrote (`/in/page.html`) to `/out/page.pdf` with the SAME renderer the desktop
    plane runs in-process (`llm_core.browser.render_with_playwright`, on the Chromium baked
    at /ms-playwright). Nothing else is mounted: no checkout, no work volume, no env. It
    calls the renderer DIRECTLY and never the seam's dispatcher — inside the cage, a
    dispatcher could pick the cage again and spawn a container from inside a container.

  PHASE capture  — network: NONE (loopback only, zero egress). /work is an OVERLAY mount
    (writable to the container, but writes land in an ephemeral upper — node_modules integrity
    from phase 1 is preserved), so the dev server's in-tree caches (.next/.vite/…) don't EROFS.
    Boots the dev server on localhost from /work/app and writes result.json to /out. It no
    longer READS the page — the screenshot + DOM walk was the design twin's and went with it;
    the phase name is the wire contract (podman.py, Dockerfile.cage) and stays. HOME still
    moves to the writable /tmp (rootfs is read-only).

Imports nothing from the orchestrator. Every repo-attributable failure is a written,
countable §5 outcome; only genuine infra faults become reason_code=cage_error.
"""

import argparse
import json
import os
import shutil

SPEC_PATH = '/spec.json'
IN_HTML = '/in/page.html'
OUT_PDF = '/out/page.pdf'
RENDER_JSON = '/out/render.json'
PLAN_PATH = '/plan.json'
CHECKOUT = '/checkout'
WORK = '/work'
WORK_APP = '/work/app'
OUT_DIR = '/out'
INSTALL_JSON = OUT_DIR + '/install.json'
EVENTS_PATH = OUT_DIR + '/events.jsonl'
RUN_JSON = OUT_DIR + '/run.json'
PREWARM_NPM_CACHE = '/opt/varic-cache/npm'  # §3.2 tier 1; seeded into the writable npm cache


def _load_spec():
    from .types import CageLimits, ScreenSpec

    with open(SPEC_PATH) as f:
        spec = json.load(f)
    lim = spec.get('limits', {})
    limits = CageLimits(
        install_wall_s=lim.get('install_wall_s', 180),
        boot_wall_s=lim.get('boot_wall_s', 90),
        capture_wall_s=lim.get('capture_wall_s', 60),
        # Read, not defaulted-and-ignored: the run phase had NO in-cage wall of its own, so
        # a plan that legitimately hangs was stopped only by the host's `--timeout` -- which
        # kills the container without ever writing run.json, and the host then reports the
        # unhelpful "the cage produced no result" instead of "it ran out of time".
        run_wall_s=lim.get('run_wall_s', 900),
    )
    screens = [ScreenSpec(name=s['name'], route=s['route']) for s in spec.get('screens', [])]
    return spec, limits, screens


def _phase_install() -> int:
    """PHASE 1: install into the writable work volume; write /out/install.json."""
    from .boot import run_install_phase

    spec, limits, _ = _load_spec()
    # HOME on the writable /work (rootfs is read-only); JS postinstalls write ~/.cache etc.
    home = os.environ.get('HOME') or '/work/home'
    os.makedirs(home, exist_ok=True)
    # Seed the warmed npm cache (§3.2 tier 1) into the writable cache so npm finds tarballs
    # offline. Read-only baked cache → writable /work/.npm.
    npm_cache = os.environ.get('NPM_CONFIG_CACHE') or '/work/.npm'
    if os.path.isdir(PREWARM_NPM_CACHE) and not os.path.isdir(npm_cache):
        shutil.copytree(PREWARM_NPM_CACHE, npm_cache, dirs_exist_ok=True)
    shutil.copytree(CHECKOUT, WORK_APP, symlinks=True, dirs_exist_ok=True)

    inst = run_install_phase(WORK_APP, spec.get('dev_cmd'), dict(os.environ), limits)
    _write_json(INSTALL_JSON, inst)
    return 0


def _read_install() -> dict:
    """PHASE 2 reads phase 1's install.json for the resolved cmd + install_ms. Defensive: a
    missing/garbage file falls back to in-cage detection (never crashes the capture phase)."""
    try:
        with open(INSTALL_JSON) as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        cmd = data.get('detected_cmd')
        return {
            'detected_cmd': cmd if isinstance(cmd, list) else None,
            'install_ms': int(data.get('install_ms') or 0),
        }
    except (OSError, ValueError):
        return {}


def _phase_capture() -> int:
    """PHASE 2: boot + capture from the RO work volume; write /out/result.json."""
    from .boot import run_capture_phase
    from .types import REASON_CAGE_ERROR, BootResult, CageError

    spec, limits, screens = _load_spec()
    inst = _read_install()
    # HOME must be WRITABLE and /work is read-only in this phase → put it on /tmp.
    home = '/tmp/home'
    os.makedirs(home, exist_ok=True)
    env = {**os.environ, 'HOME': home}
    try:
        result = run_capture_phase(
            WORK_APP,
            inst.get('detected_cmd') or spec.get('dev_cmd'),
            screens,
            env,
            limits,
            install_ms=inst.get('install_ms', 0),
        )
    except CageError as exc:
        result = BootResult(ok=False, reason=str(exc), reason_code=REASON_CAGE_ERROR)
    except Exception as exc:  # anything else in here is OUR fault, not the repo's
        result = BootResult(
            ok=False, reason=f'cage capture fault: {exc}', reason_code=REASON_CAGE_ERROR
        )
    _write_result(result)
    return 0


def _phase_render() -> int:
    """PHASE render: /in/page.html → /out/page.pdf. Writes render.json either way.

    The HOST decides what a failure means (it reads the pdf or it does not), so nothing
    here is load-bearing but the bytes; render.json is for the box's logs.
    """
    from llm_core.browser import render_with_playwright

    os.makedirs(OUT_DIR, exist_ok=True)
    # HOME must be writable (rootfs is read-only) — Chromium writes a profile under it.
    os.makedirs('/tmp/home', exist_ok=True)
    os.environ['HOME'] = '/tmp/home'
    try:
        with open(IN_HTML, encoding='utf-8', errors='replace') as f:
            html = f.read()
        data = render_with_playwright(html)
    except Exception as exc:  # noqa: BLE001 — the host reads the absence of a PDF
        _write_json(RENDER_JSON, {'ok': False, 'reason': f'{type(exc).__name__}: {exc}'[:500]})
        return 0
    with open(OUT_PDF, 'wb') as f:
        f.write(data)
    _write_json(RENDER_JSON, {'ok': True, 'bytes': len(data)})
    return 0


def main() -> int:
    from .types import CageError

    ap = argparse.ArgumentParser(prog='python -m devtools.cage.cage_entrypoint')
    ap.add_argument('--phase', choices=['install', 'capture', 'render'], required=True)
    args = ap.parse_args()
    phases = {'install': _phase_install, 'capture': _phase_capture, 'render': _phase_render}
    try:
        return phases[args.phase]()
    except CageError as exc:
        _fault(args.phase, str(exc))
        return 0
    except Exception as exc:  # any uncaught fault in here is OURS, written as cage_error
        _fault(args.phase, f'cage entrypoint fault: {exc}')
        return 0


def _fault(phase: str, reason: str) -> None:
    from .types import REASON_CAGE_ERROR

    payload = {
        'ok': False,
        'reason': reason,
        'reason_code': REASON_CAGE_ERROR,
        'detected_cmd': None,
        'install_ms': 0,
    }
    target = {
        'install': INSTALL_JSON,
        'run': RUN_JSON,
        'render': RENDER_JSON,
    }.get(phase, OUT_DIR + '/result.json')
    _write_json(target, payload)


def _write_json(path: str, payload: dict) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    with open(path, 'w') as f:
        json.dump(payload, f)


def _write_result(result) -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    out = {
        'ok': result.ok,
        'reason': result.reason,
        'reason_code': result.reason_code,
        'detected_cmd': result.detected_cmd,
        'install_ms': result.install_ms,
        'boot_ms': result.boot_ms,
        'screens': [],
    }
    # Artifacts ride as their OWN /out files, never inlined into result.json. The boot phase
    # produces none today (the design twin's renderer is gone), so this loop is the writer
    # half of a channel whose reader — and whose containment guards — stay live.
    for sc in result.screens:
        png_name = f'{sc.name}.png'
        with open(os.path.join(OUT_DIR, png_name), 'wb') as f:
            f.write(sc.png_bytes)
        out['screens'].append({'name': sc.name, 'png': png_name, 'dump': sc.dump})
    with open(os.path.join(OUT_DIR, 'result.json'), 'w') as f:
        json.dump(out, f)


if __name__ == '__main__':
    raise SystemExit(main())
