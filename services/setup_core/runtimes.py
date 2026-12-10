"""The language runtimes a repository declares, and which exact versions satisfy it (R743).

The repository decides: its own version files (`runtimes_files`) name Python, Node, Go, Java,
Rust and Ruby, and Varic installs exactly those before the setup agent's first turn -- the
agent never installs, switches or builds one (`classify_runtime`). This module is the policy
and the words; installing is `setup_engine.runtime_install`'s.

- `detect` reads, never executes. A value that is not a version (`ref:main`, `path:/etc`,
  `system`, `18; touch x`) is disclosed and ignored, never passed on.
- `valid_version` is the wall before any argv: nothing else reaches an installer.
- `candidates` orders exact versions: the one asked, else the newest prebuilt patch of the
  same minor (disclosed); a range takes Varic's default when it satisfies, else the highest
  release inside it -- a lower bound is a minimum, not a request for the newest.
- `satisfied_by` matches at the precision declared: `18` takes any 18.x, `3.9.5` only 3.9.5.

Stdlib leaf, shared by both planes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from setup_core import runtimes_files as files
from setup_core.runtimes_semver import (
    BUILD_VERSION,
    key,
    newest_first,
    satisfies,
    stable,
    valid_range,
)

LANGS = ('python', 'node', 'go', 'java', 'rust', 'ruby')
CONSENT_PROGRAM = 'varic-runtimes'
#: What a language the repository uses without naming a version gets, when the machine has
#: none. Bumped by PR. Go's '' is the newest stable release.
DEFAULTS = {
    'python': '3.12',
    'node': 'lts',
    'go': '',
    'java': '21',
    'rust': 'stable',
    'ruby': '3.3',
}
#: About how much one install takes, for the question on a laptop. "About", and said so.
SIZE_MB = {
    'python': 80, 'node': 110, 'go': 230, 'java': 320, 'rust': 600, 'ruby': 60,
    'maven': 10, 'gradle': 140,
}  # fmt: skip
LABELS = {
    'python': 'Python',
    'node': 'Node',
    'go': 'Go',
    'java': 'Java',
    'rust': 'Rust',
    'ruby': 'Ruby',
}
#: Node's long-term-support lines by codename (`lts/hydrogen`). Bumped by PR.
LTS = {
    'argon': 4, 'boron': 6, 'carbon': 8, 'dubnium': 10, 'erbium': 12, 'fermium': 14,
    'gallium': 16, 'hydrogen': 18, 'iron': 20, 'jod': 22, 'krypton': 24,
}  # fmt: skip
JAVA_VENDORS = ('temurin', 'zulu', 'corretto')
TOOLS = ('maven', 'gradle')
#: Implementations Varic does not install: a named stop, never a substitute.
_UNSUPPORTED = re.compile(
    r'^(pypy|graalpy|ironpython|jython|stackless|micropython|anaconda|miniconda|miniforge|'
    r'mambaforge|jruby|truffleruby|mruby|rbx|graalvm|graal)'
)
_TAILS = {
    'python': '`python` and `python3` are this one.',
    'node': '`npm`, and `pnpm`/`yarn` through corepack, run on it.',
    'go': '`GOTOOLCHAIN=local`: go never fetches another toolchain.',
    'java': '`JAVA_HOME` points at it.',
    'rust': '`cargo` and `rustc` are this one.',
    'ruby': '`gem` and `bundle` run on it.',
}


@dataclass(frozen=True)
class Need:
    lang: str
    spec: str
    kind: str  # 'exact' | 'prefix' | 'range' | 'channel' | 'present'
    source: str
    vendor: str = ''
    extras: tuple = ()
    note: str = ''


@dataclass(frozen=True)
class Resolved:
    lang: str
    version: str
    asked: str
    source: str
    how: str  # 'store' | 'prebuilt' | 'compiled' | 'machine' | 'image'
    bin_dirs: tuple = ()
    env: tuple = ()
    size_mb: int = 0
    note: str = ''


class RuntimeStop(Exception):
    """A runtime the run cannot have. `.sentence` is the named stop, in plain words. `whole`:
    the sentence already says what to do, so it is the stop as it stands (no generic frame)."""

    def __init__(self, sentence: str, *, whole: bool = False):
        super().__init__(sentence)
        self.sentence = sentence
        self.whole = whole


def valid_version(lang: str, v: str) -> bool:
    """The argv wall: an exact version, a prefix or a channel, and nothing else."""
    v = str(v or '')
    if lang == 'node' and re.fullmatch(r'lts(/[a-z]+)?', v):
        return v == 'lts' or v[4:] in LTS
    if lang == 'rust' and re.fullmatch(r'stable|beta|nightly(-\d{4}-\d{2}-\d{2})?', v):
        return True
    if lang == 'java':
        vendors = '|'.join(JAVA_VENDORS)
        return bool(re.fullmatch(rf'(?:(?:{vendors})-)?{BUILD_VERSION}', v))
    return (lang in LANGS or lang in TOOLS) and bool(re.fullmatch(r'\d+(?:\.\d+){0,2}', v))


def _clean(lang: str, raw: str) -> str:
    v = str(raw or '').strip().lower()
    v = v[1:] if re.match(r'v\d', v) else v
    if lang == 'python' and v.startswith('python-'):
        v = v[7:]
    if lang == 'ruby':
        v = re.sub(r'-?p\d+$', '', v[5:] if v.startswith('ruby-') else v)
    if lang == 'go' and re.match(r'go\d', v):
        v = v[2:]
    if lang == 'java':
        v = re.sub(r'^1\.(\d+)$', r'\1', v)
    return re.sub(r'\.[x*]$', '', re.sub(r'\.[x*]$', '', v))


def _normalize(lang: str, raw: str, how: str) -> tuple | None:
    """`(spec, kind, vendor)` for a value a file wrote, or None when it is not a version."""
    text = ' '.join(str(raw).split())
    v = _clean(lang, text)
    if lang == 'node':
        if v in ('node', 'stable', 'current'):
            return '', 'present', ''
        v = 'lts' if v in ('lts/*', 'lts') else v
        if valid_version('node', v) and v.startswith('lts'):
            return v, 'channel', ''
    if lang == 'rust' and valid_version('rust', v) and not v[0].isdigit():
        return v, 'channel', ''
    vendor = ''
    if lang == 'java':
        m = re.fullmatch(rf'({"|".join(JAVA_VENDORS)})-(.+)', v)
        vendor, v = (m.group(1), _clean('java', m.group(2))) if m else ('temurin', v)
    if _UNSUPPORTED.match(v):
        return v, 'exact', vendor
    if how == 'major' and re.fullmatch(r'\d+', v):
        return v, 'prefix', vendor
    if valid_version(lang, v) and v[:1].isdigit():
        parts = len(v.split('+')[0].split('.'))
        return v, 'exact' if parts >= 3 else 'prefix', vendor
    if lang != 'java' and valid_range(text) and re.search(r'[<>=~^|*x ,-]', text):
        return text, 'range', ''
    return None


def _shown(raw) -> str:
    """A repository's text, safe to put in front of a model: short, printable, no backticks."""
    s = re.sub(r'[^\x20-\x7e]', '?', str(raw)).replace('`', "'")
    return s[:40] + ('...' if len(s) > 40 else '')


def _agree(a: Need, b: Need) -> bool:
    if 'range' in (a.kind, b.kind):
        r, v = (a, b) if a.kind == 'range' else (b, a)
        return (
            v.kind == 'range'
            or v.kind == 'channel'
            or satisfies(r.spec, v.spec, npm=r.lang == 'node')
        )
    if a.kind == 'channel' or b.kind == 'channel':
        return a.spec == b.spec
    ka, kb = key(a.spec), key(b.spec)
    n = min(len(ka), len(kb))
    return ka[:n] == kb[:n]


def _choose(root: str, lang: str, rows: list) -> Need | None:
    chosen, present, others, notes = None, None, [], []
    for row in rows:
        source, raw, how = row[:3]
        note, extras = (row[3] if len(row) > 3 else ''), (row[4] if len(row) > 4 else ())
        if how == 'present':
            present = present or source
            continue
        if raw is None or raw == '':
            continue
        got = _normalize(lang, raw, how)
        if got is None:
            notes.append(f'`{source}` says `{_shown(raw)}`, which is not a version; ignored')
            present = present or source
            continue
        if got[1] == 'present':
            present = present or source
            continue
        need = Need(lang, got[0], got[1], source, got[2], tuple(extras), note)
        if chosen is None:
            chosen = need
        else:
            others.append(need)
    if chosen is None and present is None:
        return None
    label = LABELS[lang]
    for o in others:
        if not _agree(chosen, o) and not any(f'`{o.source}`' in n for n in notes):
            notes.append(
                f'`{o.source}` asks for {o.spec}; only one {label} can be first on the PATH and '
                f'it is {chosen.spec} from `{chosen.source}`'
            )
    if chosen is not None and chosen.note:
        notes.insert(0, chosen.note)
    base = chosen or Need(lang, '', 'present', present)
    extras = base.extras
    if lang == 'java':
        anchor = (present or base.source).rpartition('/')[0]
        extras = extras + files.java_extras(root, anchor)
    return Need(lang, base.spec, base.kind, base.source, base.vendor, extras, '. '.join(notes))


def detect(root: str) -> list:
    """One Need per language the repository uses, in LANGS order; a repository with no
    language files gives []. Precedence: the root, then shallower folders, then name order;
    inside a folder, the order of the files in `runtimes_files`. What loses is in `note`."""
    rows = {lang: [] for lang in LANGS}
    for d in files.dirs(root):
        for lang in LANGS:
            rows[lang] += files.PARSERS[lang](root, d)
    return [n for n in (_choose(root, lang, rows[lang]) for lang in LANGS) if n]


def default_need(lang: str, source: str = '') -> Need:
    spec = DEFAULTS[lang]
    kind = 'channel' if spec in ('lts', 'stable') else 'prefix'
    return Need(lang, spec, kind, source, 'temurin' if lang == 'java' else '')


def _bare(lang: str, version: str) -> str:
    v = _clean(lang, version)
    return v.split('-', 1)[1] if lang == 'java' and re.match(r'[a-z]+-\d', v) else v


def _vendor_ok(need: Need, v: str) -> bool:
    if need.lang == 'java':
        return v.startswith(f'{need.vendor or "temurin"}-')
    return v[:1].isdigit()


def _lts_majors(spec: str) -> set:
    return {LTS[spec[4:]]} if spec.startswith('lts/') else set(LTS.values())


def satisfied_by(need: Need, version: str) -> bool:
    """`version` (a machine's, an image's, a recorded one) is what the repository asks for, at
    the precision it asked."""
    v = str(version or '').strip()
    if need.lang == 'java' and re.match(r'[a-z]+-\d', v.lower()):
        if need.vendor and not v.lower().startswith(f'{need.vendor}-'):
            return False
    v = _bare(need.lang, v)
    k = key(v)
    if need.kind == 'channel':
        if need.lang == 'node':
            return bool(k) and stable(v) and k[0] in _lts_majors(need.spec)
        return need.spec == 'stable' and bool(k) and stable(v) or v == need.spec
    if not k or not stable(v):
        return False
    if need.kind == 'present':
        return True
    if need.kind == 'range':
        return satisfies(need.spec, v, npm=need.lang == 'node')
    if not valid_version(need.lang, need.spec) and need.spec:
        return False
    want = key(need.spec)
    if need.kind == 'exact' and need.lang != 'java':
        return k[:3] == want
    return k[: len(want)] == want


def _unsupported(need: Need) -> RuntimeStop:
    label = LABELS[need.lang]
    return RuntimeStop(
        f'This project asks for {need.spec} (`{need.source}`), which is not the standard '
        f'{label}: Varic installs only that, and stops here rather than let setup improvise one.'
    )


def candidates(need: Need, available: list, *, prior: str = '') -> list:
    """Exact versions to try, best first. Raises RuntimeStop when nothing can satisfy `need`.

    `available`: the releases the installer knows (`mise ls-remote`). For an exact need, the
    first entry is the version asked; what follows are the same minor's other releases, newest
    first -- the installer tries prebuilt builds down the list and compiles the first (Python,
    Ruby) only when none is prebuilt. `prior`: the version the last recipe recorded, first
    while it still satisfies the repository."""
    if need.kind in ('exact', 'prefix', 'channel') and need.spec:
        if not valid_version(need.lang, need.spec):
            raise _unsupported(need)
    pool = [v for v in available or () if stable(v) and _vendor_ok(need, v)]
    out = [prior] if prior and valid_version(need.lang, prior) and satisfied_by(need, prior) else []
    if need.kind == 'present':
        out += candidates(default_need(need.lang, need.source), available)
    elif need.kind == 'channel' and need.lang == 'rust':
        out.append(need.spec)
    elif need.kind == 'channel':
        out += newest_first(v for v in pool if satisfied_by(need, v))
    elif need.kind == 'exact':
        want = key(need.spec)
        same = newest_first(v for v in pool if key(_bare(need.lang, v))[: len(want)] == want)
        if need.lang != 'java' or '+' in need.spec or not same:
            vendor = f'{need.vendor or "temurin"}-' if need.lang == 'java' else ''
            out.append(vendor + need.spec)
        out += same
        out += newest_first(v for v in pool if key(_bare(need.lang, v))[:2] == want[:2])
    elif need.kind == 'prefix':
        out += newest_first(v for v in pool if satisfied_by(need, v))
    elif need.kind == 'range':
        try:
            out += [
                v for v in candidates(default_need(need.lang), available) if satisfied_by(need, v)
            ]
        except RuntimeStop:
            pass
        out += newest_first(v for v in pool if satisfied_by(need, v))
    seen: set = set()
    out = [v for v in out if not (v in seen or seen.add(v))]
    if not out:
        label = LABELS[need.lang]
        asked = need.spec or "Varic's default"
        raise RuntimeStop(
            f'This project asks for {label} {asked} (`{need.source}`), and no {label} release '
            f'Varic can install matches it. Varic stops here rather than let setup improvise a '
            f'{label}.'
        )
    return out


def _line(r: Resolved, need: Need | None) -> str:
    label, asked, src = LABELS[r.lang], r.asked, r.source
    version = _bare(r.lang, r.version)
    if need is not None and need.kind == 'exact' and key(version)[: len(key(asked))] != key(asked):
        minor = '.'.join(asked.split('.')[:2])
        why = r.note or f'there is no prebuilt {asked} here, so the newest {minor}'
        said = f'`{src}` asks for {asked}; {why}.'
    elif need is not None and need.kind == 'range':
        said = f'`{src}` asks for `{asked}`; this is the release in that range Varic picked.'
    else:
        said = f'`{src}` says {asked}.' + (f' {r.note}.' if r.note else '')
    if r.how == 'compiled':
        said += ' Built from source by Varic.'
    elif r.how in ('machine', 'image'):
        said += (
            ' Already on this machine.' if r.how == 'machine' else ' Already in the sandbox image.'
        )
    tail = _TAILS[r.lang]
    extras = need.extras if need else ()
    for tool in ('maven', 'gradle'):
        if f'tool:{tool}' in extras:
            tail += f' {tool.capitalize()} is installed too (the project has no wrapper).'
    if need is not None and need.note:
        tail += f' {need.note}.'
    if ('CGO_ENABLED', '0') in r.env:
        tail += (f' CGO_ENABLED=0 is set by Varic: a cgo program Go {r.version} builds does not '
                 'run here (macOS 26: "dyld: missing LC_UUID"), and a pure-Go one does.')  # fmt: skip
    return f'- {label} {r.version} -- {said}\n  {tail}'


def facts_block(resolved: list, needs: list) -> str:
    """What the agent is told is on its PATH. '' for a repository with no language files."""
    if not needs:
        return ''
    by_lang = {r.lang: r for r in resolved or ()}
    lines, undeclared = [], []
    for need in needs:
        r = by_lang.get(need.lang)
        label = LABELS[need.lang]
        if r is None:
            lines.append(
                f'- {label} -- `{need.source}` asks for {need.spec or "it"}, and Varic could not '
                'install it here. If the PATH does not have it, stop and name it in `blocked_by`.'
                + (f' {need.note}.' if need.note else '')
            )
        elif need.kind == 'present':
            whose = "this machine's" if r.how in ('machine', 'image') else "Varic's default,"
            undeclared.append(f'{label} (using {whose} {r.version})')
        else:
            lines.append(_line(r, need))
    lines.append(f'- Not declared: {", ".join(undeclared) if undeclared else "none"}.')
    names = sorted({k for r in resolved or () for k, _ in r.env})
    if names:
        lines.append(f'Set for every command: {" / ".join(names)}.')
    return (
        "## Runtimes (installed by Varic from this repository's own files -- first on the PATH)\n"
        + '\n'.join(lines)
        + '\nThese are the versions this setup runs with. Do not change them. If the project '
        'needs something\nnot listed here, stop and name it in `blocked_by`.'
    )


def runbook_section(resolved: list) -> str:
    """The `## Runtimes` section Varic appends to the runbook: deterministic, not the model's.
    What Varic installed and what was already there are said apart (never "Varic installs" a
    runtime the machine or the sandbox image brought)."""

    def row(r: Resolved) -> str:
        why = f'`{r.source}` asks for {r.asked}' if r.asked else f'`{r.source}`; not declared'
        cgo = '; Varic sets CGO_ENABLED=0' if ('CGO_ENABLED', '0') in r.env else ''
        return f'- {LABELS[r.lang]} {r.version} ({why}{cgo})'

    ours = [row(r) for r in resolved or () if r.how not in ('machine', 'image')]
    theirs = [row(r) for r in resolved or () if r.how in ('machine', 'image')]
    if not ours and not theirs:
        return ''
    where = 'in the sandbox image' if any(r.how == 'image' for r in resolved) else 'on this machine'
    parts = ['## Runtimes']
    if ours:
        parts.append("Varic installed, before setup started, from the repository's own version "
                     'files:\n\n' + '\n'.join(ours))  # fmt: skip
    if theirs:
        parts.append(f'Already {where}:\n\n' + '\n'.join(theirs))
    return '\n\n'.join(parts)


def source_of(r: Resolved) -> str:
    """`plan.runtimes`' source: 'store' (Varic installed it), 'machine' or 'image'."""
    return r.how if r.how in ('machine', 'image') else 'store'


def record(resolved: list) -> dict:
    """`plan.runtimes`, `{lang: {version, source}}`: what the next capture prefers while it
    still satisfies the repository, and where it came from."""
    return {r.lang: {'version': r.version, 'source': source_of(r)} for r in resolved or ()}


def consent(pending: list, store_label: str) -> tuple:
    """`(argv, reason)` of the one laptop question before the agent starts. The argv is a
    grant token (`CONSENT_PROGRAM`), never a command anything runs."""
    argv = [CONSENT_PROGRAM, 'install', *(f'{r.lang}@{r.version}' for r in pending)]
    total = sum(r.size_mb or SIZE_MB.get(r.lang, 0) for r in pending)
    parts = [
        f'{LABELS[r.lang]} {r.version} (`{r.source}`'
        + (f' asks {r.asked})' if r.asked and r.asked != r.version else ')')
        for r in pending
    ]
    reason = (
        f'Varic installs the runtimes this project declares, once, into {store_label} '
        f'(about {total} MB): {", ".join(parts)}. Setup cannot run this project without them.'
    )
    return argv, reason


def consent_question(argv: list, *, where: str) -> str:
    """The card's question for `consent`'s token: `varic-runtimes install python@3.9.21 ...`."""
    named = [a.partition('@') for a in argv[2:]]
    said = [f'{LABELS.get(lang, lang)} {v}' for lang, _, v in named]
    listing = ', '.join(said[:-1]) + f' and {said[-1]}' if len(said) > 1 else ''.join(said)
    return f'Install {listing or "the runtimes this project declares"} for this project on {where}?'
