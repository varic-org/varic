#!/usr/bin/env python3
"""File-size ceiling — a RATCHET, not a wall.

    infra/scripts/check_file_size.py            # the gate (CI + local)
    infra/scripts/check_file_size.py --update   # re-baseline after shrinking a file
    infra/scripts/check_file_size.py --top 20   # what to split next

THE RULE
--------
A source file may not exceed CEILING lines. Files that already did on the day this landed
are listed in file_size_baseline.txt with the size they had, and each may only ever get
SMALLER. So:

    new file over the ceiling            -> RED
    baselined file grows past its entry  -> RED
    baselined file shrinks               -> fine, and the gate says the baseline can tighten
    baselined file deleted or now under  -> RED (stale entry; run --update)

WHY A RATCHET AND NOT A PLAIN IGNORE LIST
-----------------------------------------
145 of 794 in-scope files are over 500 lines, and the 77 non-test ones hold 65% of all
non-test source. A hard wall on day one would mean rewriting `devtools/api/__init__.py` (10,427
lines) before anyone could ship anything, so it would be switched off within a week. A
plain ignore list has the opposite failure: those files keep growing and the list quietly
becomes the norm — which is exactly what happened to the old prose rule in
CODEBASE_RULEBOOK.md, where the recorded figure for api.py drifted from 4,318 to 10,427
with nothing noticing.

(Those counts are POST-`ruff format`. The formatter traded line length for line count, so
they run higher than the pre-format audit figures — 9,457 for api.py, not 10,427. Sizes are
only comparable within one formatting regime.)

Recording the CURRENT size means the offenders can only pay down. The list is the backlog,
and it is visible in every diff that touches it.

WHY ONE SCRIPT FOR PYTHON AND TYPESCRIPT
----------------------------------------
ESLint has `max-lines`; ruff has no file-length rule at all (checked: none of its 969).
Splitting the policy across two tools would mean two ceilings, two baselines and two ways
to grant an exception. One ceiling, one list, one command.
"""

import argparse
import os
import subprocess
import sys

# A Windows console defaults to a legacy codepage (cp1252 here), which cannot encode the
# check mark this script prints on success: the ceiling PASSED and the hook still failed,
# with a UnicodeEncodeError that names neither file sizes nor the commit. Force UTF-8 on
# the streams where the runtime supports it (3.7+); `errors='replace'` keeps a terminal
# that still cannot render a glyph from breaking a commit over one character.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, 'reconfigure'):
        _stream.reconfigure(encoding='utf-8', errors='replace')

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BASELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'file_size_baseline.txt')

CEILING = 500

# Extensions that are hand-written source. Anything not listed is out of scope.
EXTS = ('.py', '.ts', '.tsx', '.js', '.jsx')

# Not hand-written, or not ours. Mirrors the exclusions in pyproject.toml's [tool.ruff]
# and eslint.config.js — a file excluded from formatting has no business being sized.
EXCLUDE_DIRS = (
    'node_modules/',
    'apps/desktop/build/',
    '.claude/worktrees/',
    'graphify-out/',
    'dist-releases/',
    '.venv/',
    'dist/',
    # Spelled out in full ON PURPOSE: the 'dist/' entry above is matched with
    # rel.startswith(), so it only ever covers a REPO-ROOT dist/. The extension's bundle
    # output lands in apps/extension/dist/ and would otherwise be sized as hand-written
    # source.
    'apps/extension/dist/',
    'services/backend/devtools/cage/fixtures/',
)
EXCLUDE_PARTS = ('/migrations/', '/fixtures/', '/memory_bench_fixtures/')
EXCLUDE_NAMES = ('model_catalog_gen.py',)  # GENERATED — byte-compared to its generator


def in_scope(rel: str) -> bool:
    if not rel.endswith(EXTS):
        return False
    if rel.startswith(EXCLUDE_DIRS) or os.path.basename(rel) in EXCLUDE_NAMES:
        return False
    return not any(p in f'/{rel}' for p in EXCLUDE_PARTS)


def tracked_files():
    out = subprocess.run(
        ['git', '-C', ROOT, 'ls-files', '-z'], capture_output=True, text=True, check=True
    ).stdout
    return sorted(f for f in out.split('\0') if f and in_scope(f))


def line_count(rel: str) -> int:
    path = os.path.join(ROOT, rel)
    try:
        with open(path, 'rb') as f:
            return sum(1 for _ in f)
    except OSError:
        return -1


def read_baseline() -> dict:
    if not os.path.exists(BASELINE):
        return {}
    out = {}
    with open(BASELINE) as f:
        for line in f:
            line = line.split('#', 1)[0].strip()
            if not line:
                continue
            size, _, rel = line.partition(' ')
            out[rel.strip()] = int(size)
    return out


def write_baseline(sizes: dict) -> None:
    with open(BASELINE, 'w') as f:
        f.write(_HEADER.format(ceiling=CEILING, count=len(sizes)))
        for rel in sorted(sizes, key=lambda r: (-sizes[r], r)):
            f.write(f'{sizes[rel]} {rel}\n')


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--update', action='store_true', help='rewrite the baseline from disk')
    ap.add_argument('--top', type=int, metavar='N', help='list the N largest files and exit')
    args = ap.parse_args()

    files = tracked_files()
    sizes = {rel: line_count(rel) for rel in files}

    if args.top:
        for rel in sorted(sizes, key=lambda r: -sizes[r])[: args.top]:
            print(f'  {sizes[rel]:>6}  {rel}')
        return 0

    over = {rel: n for rel, n in sizes.items() if n > CEILING}

    if args.update:
        write_baseline(over)
        print(f'file-size: baselined {len(over)} file(s) over {CEILING} lines')
        return 0

    baseline = read_baseline()
    new_over = sorted(set(over) - set(baseline))
    grew = sorted(rel for rel in set(over) & set(baseline) if over[rel] > baseline[rel])
    stale = sorted(set(baseline) - set(over))
    shrunk = sorted(rel for rel in set(over) & set(baseline) if over[rel] < baseline[rel])

    if new_over:
        print(f'\n✗ {len(new_over)} file(s) over the {CEILING}-line ceiling and not baselined:')
        for rel in new_over:
            print(f'    {sizes[rel]:>6}  {rel}')
        print('\n  Split it. The ceiling is not advisory — it is the one thing standing')
        print('  between this repo and another 9,000-line module.')
    if grew:
        print(f'\n✗ {len(grew)} baselined file(s) GREW:')
        for rel in grew:
            print(f'    {baseline[rel]:>6} -> {sizes[rel]:<6}  {rel}')
        print('\n  These may only shrink. Put the new code somewhere else, or take the')
        print('  opportunity to split the file you are already editing.')
    if stale:
        print(f'\n✗ {len(stale)} baseline entry(ies) no longer apply (deleted, or now under):')
        for rel in stale:
            now = sizes.get(rel)
            print(f'    {rel}  ({"gone" if now is None else f"now {now}"})')
        print('\n  Run `infra/scripts/check_file_size.py --update` to bank the win.')

    if new_over or grew or stale:
        return 1

    print(f'✓ file size: {len(files)} files, ceiling {CEILING}, {len(baseline)} grandfathered')
    if shrunk:
        total = sum(baseline[r] - sizes[r] for r in shrunk)
        print(f'  {len(shrunk)} baselined file(s) shrank by {total} lines — `--update` to tighten')
    return 0


_HEADER = """# File-size baseline — the grandfathered offenders, and the size each may not exceed.
#
# Format: `<max-lines> <path>`. Generated by `infra/scripts/check_file_size.py --update`;
# ordered largest-first so the top of this file is the backlog, in priority order.
#
# THESE MAY ONLY SHRINK. A baselined file that grows fails the gate; one that drops under
# the {ceiling}-line ceiling must be removed from this list (`--update`). Nothing may be added
# here by hand — a NEW file over the ceiling is a file that needs splitting, not an entry.
#
# {count} entries. Every one is a file a new engineer will have to read in full to change
# one line of it.
"""


if __name__ == '__main__':
    sys.exit(main())
