"""Dev-grade basket harness (docs/CAGE_DESIGN.md §4, §8).

    python -m devtools.cage.harness <target> [--executor inline|cage] [--runtime runc|runsc] [--json]

Points the real cage executor at a "messy repos basket", runs boot_and_capture on
each entry, and prints BootResult.reason_code counts + the boot-success number
(honest outcomes / total). ≥70% is the §8 go/no-go for boot-from-source. NEVER fakes
a run — it invokes the real executor; a live cage run additionally needs Podman.

Basket format
-------------
`target` is one of:
  * a directory containing `basket.json` — a JSON list of entries:
      {"name": "acme-monorepo",
       "url": "https://github.com/owner/repo",          # cloned --depth=1, OR
       "path": "checkouts/acme",                          # a local checkout dir
       "screens": [{"name": "home", "route": "/"}]}       # optional (default home '/')
  * a directory WITHOUT basket.json — each immediate subdir holding a package.json
    is one entry (name = basename, default screens).
  * a git URL (http(s):// or git@...) — a single entry cloned from it.

The messy-repos basket to add (net-new fixture repos, don't need to exist yet):
  monorepo/Turborepo · a DB-needing first screen · a non-JS (e.g. Django/Rails) frontend ·
  custom dev scripts (non-vite/next) · a Playwright/esbuild/sharp postinstall repo ·
  a repo with NO committed lockfile · a login-walled first screen (→ login_wall).
Each should exercise a distinct §5 reason_code so the metric is heterogeneous.
"""

import argparse
import collections
import json
import os
import subprocess
import sys
import tempfile

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
try:
    django.setup()
except Exception:
    pass

from devtools.cage import (
    HONEST_REASONS,
    REASON_CAGE_ERROR,
    CageLimits,
    ScreenSpec,
    build_scrubbed_env,
    get_executor,
)

_DEFAULT_SCREENS = [{'name': 'home', 'route': '/'}]


def _clone(url: str) -> str | None:
    dest = tempfile.mkdtemp(prefix='cage-basket-')
    try:
        subprocess.run(
            ['git', 'clone', '--depth=1', url, dest],
            capture_output=True,
            text=True,
            timeout=180,
            check=True,
        )
        return dest
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        # stderr — a warning on stdout corrupts the --json payload the hard gate parses
        print(f'warning: failed to clone {url}: {exc}', file=sys.stderr)
        return None


def _resolve_entries(target: str) -> list[dict]:
    entries: list[dict] = []
    if os.path.isdir(target):
        manifest = os.path.join(target, 'basket.json')
        if os.path.isfile(manifest):
            with open(manifest) as f:
                for e in json.load(f):
                    screens = e.get('screens') or _DEFAULT_SCREENS
                    if e.get('url'):
                        checkout = _clone(e['url'])
                        if not checkout:
                            continue
                    else:
                        checkout = (
                            e['path']
                            if os.path.isabs(e['path'])
                            else os.path.join(target, e['path'])
                        )
                    name = e.get('name') or os.path.basename(checkout.rstrip('/'))
                    entries.append({'name': name, 'checkout': checkout, 'screens': screens})
        else:
            for sub in sorted(os.listdir(target)):
                path = os.path.join(target, sub)
                if os.path.isfile(os.path.join(path, 'package.json')):
                    entries.append({'name': sub, 'checkout': path, 'screens': _DEFAULT_SCREENS})
    else:
        checkout = _clone(target)
        if checkout:
            name = os.path.basename(target.rstrip('/')).removesuffix('.git') or 'repo'
            entries.append({'name': name, 'checkout': checkout, 'screens': _DEFAULT_SCREENS})
    return entries


def _run_entry(executor, entry: dict, runtime: str) -> dict:
    """One boot → {code, reason, boot_ms, install_ms}. `reason` carries the BootServer
    ring tail (via boot.reason_copy) — attacker-influenced text from the hostile /out,
    so it is bounded here and only ever printed, never interpolated into commands."""
    try:
        screens = [ScreenSpec(**s) for s in entry['screens']]
        result = executor.boot_and_capture(
            entry['checkout'], None, screens, build_scrubbed_env(None), CageLimits(runtime=runtime)
        )
        return {
            'code': result.reason_code or REASON_CAGE_ERROR,
            'reason': str(result.reason or '')[-600:],
            'boot_ms': int(result.boot_ms or 0),
            'install_ms': int(result.install_ms or 0),
        }
    except Exception as exc:  # never fake — a harness fault is a real cage_error
        # stderr — an error print on stdout corrupts the --json payload exactly when
        # a run fails, i.e. exactly when the hard gate needs to parse it
        print(f'error running {entry["name"]}: {exc}', file=sys.stderr)
        return {'code': REASON_CAGE_ERROR, 'reason': str(exc)[-600:], 'boot_ms': 0, 'install_ms': 0}


def main() -> int:
    ap = argparse.ArgumentParser(prog='python -m devtools.cage.harness')
    ap.add_argument('target', help='a git URL, a basket directory, or a directory of checkouts')
    ap.add_argument('--executor', choices=['inline', 'cage'], default='inline')
    ap.add_argument('--runtime', choices=['runc', 'runsc'], default='runc')
    ap.add_argument('--json', action='store_true', help='machine-readable summary')
    args = ap.parse_args()

    executor = get_executor(args.executor)
    entries = _resolve_entries(args.target)
    details = {e['name']: _run_entry(executor, e, args.runtime) for e in entries}
    results = {name: d['code'] for name, d in details.items()}

    counts = collections.Counter(results.values())
    total = len(results)
    honest = sum(c for k, c in counts.items() if k in HONEST_REASONS)
    pct = (100.0 * honest / total) if total else 0.0

    if args.json:
        # 'results' shape is pinned (hard_gate consumes {name: code}); 'details' is the
        # ADDITIVE per-entry evidence key — the gate treats it as optional (old harness).
        print(
            json.dumps(
                {
                    'results': results,
                    'counts': dict(counts),
                    'total': total,
                    'honest': honest,
                    'boot_success_pct': round(pct, 1),
                    'details': {
                        n: {
                            'reason': d['reason'],
                            'boot_ms': d['boot_ms'],
                            'install_ms': d['install_ms'],
                        }
                        for n, d in details.items()
                    },
                },
                indent=2,
            )
        )
    else:
        print(f'\ncage basket — executor={args.executor} runtime={args.runtime}\n')
        for name, det in details.items():
            print(f'  {name:<32} {det["code"]}')
            if det['reason']:  # '' on ok — reason_copy only fires on failure
                print(f'      reason: {det["reason"][-600:]}')
        print('\ncounts:')
        for code, c in counts.most_common():
            print(f'  {code:<24} {c}')
        print(f'\nboot-success: {honest}/{total} = {pct:.1f}%  (>=70% = §8 go)')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
