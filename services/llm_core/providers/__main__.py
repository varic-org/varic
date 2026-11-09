"""`python -m llm_core.providers` — what this boot will actually route, and why.

The dark launch is two env keys that intersect (R272), which means "will GPT serve chat
here?" has four possible answers and no way to see them. Reading the code tells you the
rule; reading the env tells you the values; neither tells you the ANSWER. This prints the
answer, for the process you run it in, with the reason attached to every cell.

    python -m llm_core.providers            # the grid
    python -m llm_core.providers --json     # the same, for a script

It reads nothing but the registry and the environment: no key, no network, no model. Safe
to run on a production box to answer "why is this surface still on Claude?".
"""

import argparse
import json
import os
import sys

from .registry import REGISTRY, enabled_providers, http_surfaces

#: Every surface the two-key gate knows about. A surface missing from the env is dark;
#: a surface here that nobody wired is a documentation bug, which is the point of listing
#: them rather than deriving the list from whatever happens to be switched on.
KNOWN_SURFACES = (
    'extract',
    'classify',
    'preview',
    'chat',
    'agent',
    'consul',
    'plan-review',
    'premap',
)


def routing():
    """[(surface, provider, serves, reason)] for this process, every combination."""
    lit_providers = enabled_providers()
    lit_surfaces = http_surfaces()
    rows = []
    for surface in KNOWN_SURFACES:
        for provider in sorted(REGISTRY):
            if provider not in lit_providers and surface not in lit_surfaces:
                reason = 'neither key names it'
            elif provider not in lit_providers:
                reason = f'VARIC_HTTP_PROVIDERS does not name {provider}'
            elif surface not in lit_surfaces:
                reason = f'VARIC_HTTP_SURFACES does not name {surface}'
            else:
                reason = 'both keys name it'
            rows.append(
                (surface, provider, provider in lit_providers and surface in lit_surfaces, reason)
            )
    return rows


def _render(rows):
    providers = sorted(REGISTRY)
    width = max(len(s) for s in KNOWN_SURFACES) + 2
    col = max(len(p) for p in providers) + 4
    out = [
        'llm_core routing — this process, right now',
        '',
        f'  VARIC_HTTP_PROVIDERS = {os.environ.get("VARIC_HTTP_PROVIDERS", "") or "(unset — all dark)"}',
        f'  VARIC_HTTP_SURFACES  = {os.environ.get("VARIC_HTTP_SURFACES", "") or "(unset — all dark)"}',
        '',
        '  ' + 'surface'.ljust(width) + ''.join(p.ljust(col) for p in providers),
    ]
    by_cell = {(s, p): serves for s, p, serves, _ in rows}
    for surface in KNOWN_SURFACES:
        cells = (('serves' if by_cell[(surface, p)] else 'dark').ljust(col) for p in providers)
        out.append('  ' + surface.ljust(width) + ''.join(cells))
    out += ['', '  capabilities declared by each provider:']
    for provider in providers:
        out.append(f'    {provider:<10} {", ".join(sorted(REGISTRY[provider].capabilities))}')
    dark = [r for r in rows if not r[2]]
    if dark:
        out += ['', f'  {len(dark)} of {len(rows)} cells are dark. Why the first few are:']
        for surface, provider, _serves, reason in dark[:4]:
            out.append(f'    {surface}/{provider}: {reason}')
    return '\n'.join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog='python -m llm_core.providers', description=__doc__.split('\n')[0]
    )
    ap.add_argument('--json', action='store_true', help='machine-readable rows')
    args = ap.parse_args(argv)
    rows = routing()
    if args.json:
        print(
            json.dumps(
                [
                    {'surface': s, 'provider': p, 'serves': serves, 'reason': reason}
                    for s, p, serves, reason in rows
                ],
                indent=2,
            )
        )
    else:
        print(_render(rows))
    return 0


if __name__ == '__main__':
    sys.exit(main())
