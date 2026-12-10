"""Which runtime version setup follows when the deploy files and the version files disagree (R745).

THE RULE, in order:

1. A version file (`runtime.txt`, `.python-version`, `.nvmrc`, `.tool-versions`, mise `[tools]`,
   ... -- `runtimes_files`) is the pin, and it stays primary,
2. EXCEPT when the PRODUCTION deploy evidence names a different major.minor. Then setup follows
   production and says so: "`runtime.txt` says 3.9.5, the production `Dockerfile` uses
   `python:3.11-slim`; using 3.11". What runs in production is the truth of what the code
   needs: a production image that drifts breaks the site the same day, a stale `runtime.txt`
   breaks nothing until someone reads it. A range (`requires-python = ">=3.9"`) is not a pin:
   the production version replaces it either way, disclosed.
3. With no version file for a language, the deploy evidence fills it in, best role first
   (`production`, `default`, `staging`, `ci`, `dev`), disclosed.
4. A language no version file names is ADDED only from production or default evidence: a
   workflow that sets up Node to run a linter does not make a Python repo a Node project.

"Production" is `runtimes_deploy.role`: files and workflows named prod/production/deploy/release;
when no file says production, an unqualified deploy file (a root `Dockerfile`, `Aptfile`,
`buildspec.yml`) stands for it. CI, staging and dev evidence never overrides a pin.

System packages and architecture are never acted on: setup cannot install a system package (no
apt in the cage, never on a laptop) and runs on the machine it has. They are said up front
(`facts_block`) and in a stop (`differences`), so a missing `libsndfile` is named as the cause
instead of worked around.

Stdlib leaf, shared by both planes.
"""

from __future__ import annotations

import platform
import sys

from setup_core import runtimes
from setup_core.runtimes import LABELS, LANGS, Need
from setup_core.runtimes_deploy import ROLES, Evidence, role
from setup_core.runtimes_semver import key, satisfies

_RANK = {r: i for i, r in enumerate(ROLES)}
_ARCH = {'arm64': 'arm64', 'aarch64': 'arm64', 'x86_64': 'amd64', 'amd64': 'amd64'}


def here(plane: str = 'native') -> dict:
    """This machine as a stop report compares it: CPU architecture, OS, plane. The cage runs
    the box's own architecture, so one answer serves both planes."""
    arch = _ARCH.get(platform.machine().lower(), platform.machine().lower())
    os_name = (
        'Linux'
        if plane == 'cage'
        else {'darwin': 'macOS', 'win32': 'Windows'}.get(sys.platform, 'Linux')
    )
    return {'arch': arch, 'os': os_name, 'plane': plane}


def truth(ev: Evidence, lang: str):
    """The production version of `lang`, or None: an explicit production file first, else an
    unqualified deploy file."""
    for want in ('production', 'default'):
        for s in ev.versions:
            if s.lang == lang and s.role == want:
                return s
    return None


def best(ev: Evidence, lang: str):
    seen = [s for s in ev.versions if s.lang == lang]
    return min(seen, key=lambda s: _RANK.get(s.role, 9)) if seen else None


def agrees(need: Need, version: str) -> bool:
    """`version` is what `need` asks for at major.minor (a range: inside it)."""
    if need.kind == 'range':
        return satisfies(need.spec, version, npm=need.lang == 'node')
    if need.kind == 'channel':
        return runtimes.satisfied_by(need, version)
    a, b = key(need.spec), key(version)
    n = min(2, len(a), len(b))
    return bool(n) and a[:n] == b[:n]


def _need(seen, base: Need | None, note: str) -> Need | None:
    got = runtimes._normalize(seen.lang, seen.version, 'version')
    if got is None:
        return base
    old = base.note if base is not None else ''
    return Need(
        seen.lang,
        got[0],
        got[1],
        seen.source,
        seen.vendor or got[2],
        base.extras if base is not None else (),
        '. '.join(n for n in (note, old) if n),
    )


def apply(needs: list, ev: Evidence) -> list:
    """`runtimes.detect`'s needs with the rule above applied, in LANGS order."""
    by = {n.lang: n for n in needs}
    out = []
    for lang in LANGS:
        need, prod = by.get(lang), truth(ev, lang)
        label = LABELS[lang]
        if need is not None and need.kind != 'present':
            if prod is not None and (need.kind == 'range' or not agrees(need, prod.version)):
                said = f'`{need.source}` says {runtimes._shown(need.spec)}'
                note = (f'{said}, the production `{prod.source}` uses `{prod.raw}`; '
                        f'using {prod.version}')  # fmt: skip
                need = _need(prod, need, note)
            out.append(need)
            continue
        seen = best(ev, lang) if need is not None else prod
        if seen is not None:
            note = f'No version file names {label}; `{seen.source}` uses `{seen.raw}`'
            need = _need(seen, need, note)
        if need is not None:
            out.append(need)
    return out


def _names(rows, n: int = 12) -> str:
    names = list(dict.fromkeys(r[0] for r in rows))
    return ', '.join(names[:n]) + (f' and {len(names) - n} more' if len(names) > n else '')


def _sources(rows) -> str:
    return ', '.join(f'`{s}`' for s in dict.fromkeys(r[1] for r in rows))


def _prod(rows) -> list:
    """Rows of the production (or unqualified) files; every row when there are none."""
    kept = [r for r in rows if r[2] in ('production', 'default')]
    return kept or list(rows)


def prod_arch(ev: Evidence) -> tuple:
    """`(arch, source, why)` the deploy evidence pins, or (); amd64 wins a tie."""
    archs = sorted(ev.arch, key=lambda a: (a[0] != 'amd64', _RANK.get(role(a[1]), 1)))
    return archs[0] if archs else ()


def differences(ev: Evidence, machine: dict) -> list:
    """What is different here from production, one plain sentence each."""
    out = []
    pinned = prod_arch(ev)
    if pinned and machine.get('arch') and pinned[0] != machine['arch']:
        out.append(f'production runs on {pinned[0]} (`{pinned[2]}` in `{pinned[1]}`); this '
                   f'machine is {machine["arch"]}')  # fmt: skip
    linux = [f for f in ev.files if 'ockerfile' in f or f == 'Aptfile']
    if linux and machine.get('os') not in (None, 'Linux'):
        out.append(f'production runs Linux (`{linux[0]}`); this is {machine["os"]}')
    pkgs = _prod(ev.packages)
    if pkgs:
        out.append(f'production installs system packages Varic does not install here: '
                   f'{_names(pkgs)} ({_sources(pkgs)})')  # fmt: skip
    got = _prod(ev.fetched)
    if got:
        out.append(f'production downloads or builds {_names(got, 6)} ({_sources(got)})')
    return out


def production(ev: Evidence) -> str:
    """How production runs it, in one line: its base images and setup actions."""
    rows = [s for s in ev.versions if s.role in ('production', 'default')] or ev.versions
    said = list(dict.fromkeys(f'`{s.raw}` (`{s.source}`)' for s in rows))[:4]
    procs = [p for p, _ in ev.processes][:2]
    parts = [*said, *(f'Procfile `{p}`' for p in procs)]
    return '; '.join(parts)


def facts_block(ev: Evidence, machine: dict) -> str:
    """What the agent is told about production before its first turn. '' with no evidence."""
    if not ev and not ev.processes:
        return ''
    lines = []
    for s in ev.versions:
        lines.append(f'- `{s.source}` ({s.role}): `{s.raw}` -> {LABELS[s.lang]} {s.version}')
    for image, source, r in ev.services[:8]:
        lines.append(f'- `{source}` ({r}) uses the service image `{image}`')
    for proc, source in ev.processes[:4]:
        lines.append(f'- `{source}`: `{proc}`')
    for d in differences(ev, machine):
        lines.append(f'- {d[0].upper()}{d[1:]}.')
    if ev.packages:
        lines.append(
            '- Those system packages are NOT installed here and setup cannot install them. A '
            'build or import that fails on one of them (a missing header, `libsndfile`, '
            '`pg_config`) is that, not something to work around: stop and name it.'
        )
    return (
        "## How production runs this (read from the repository's deploy files; Varic ran none "
        'of them)\n' + '\n'.join(lines) + '\nThe runtime versions above already follow '
        'production where it disagrees with a stale version file.'
    )
