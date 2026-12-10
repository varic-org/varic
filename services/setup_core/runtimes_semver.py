"""Version ranges a repository writes, read as data: PEP 440 (`>=3.8,<4`, `~=3.9`, `==3.9.*`),
npm semver (`>=18 <21`, `^18.2`, `~18.2.0`, `18.x`, `16 || 18`, `18 - 20`), Poetry (`^3.8`) and
RubyGems (`~> 3.1`). Only what picking a runtime needs: a comparison over release numbers. Pre-
releases are never picked, so they are never compared.

Stdlib leaf for `runtimes`.
"""

from __future__ import annotations

import re

_NUM = re.compile(r'\d+(?:\.\d+)*')
_CLAUSE = re.compile(r'^(~>|~=|===|==|!=|>=|<=|>|<|\^|~|=)?\s*v?([0-9xX*]+(?:\.[0-9xX*]+)*)$')
#: What a range may contain at all: digits, operators, wildcards, separators. Anything else
#: (`;`, a letter that is not x, a path) is not a range.
RANGE_CHARS = re.compile(r'^[0-9xX*.,<>=!~^|\s-]+$')


def key(version: str) -> tuple:
    """Release numbers of `version`, `('temurin-17.0.13+11'` -> (17, 0, 13, 11))`."""
    v = str(version or '')
    v = v.split('-', 1)[1] if re.match(r'^[a-z]+-\d', v) else v
    head, _, build = v.partition('+')
    m = _NUM.match(head.lstrip('v'))
    nums = tuple(int(p) for p in m.group(0).split('.')) if m else ()
    b = re.match(r'\d+', build)  # Temurin's `+9.0.LTS`: the build is 9
    return nums + ((int(b.group(0)),) if b else ())


def stable(version: str) -> bool:
    """A release, not a preview: `3.13.0`, `temurin-21.0.5+11`; never `3.13.0rc1`, `1.22rc1`,
    `3.13t` (free-threaded), `3.4.0-preview1`."""
    v = str(version or '')
    v = v.split('-', 1)[1] if re.match(r'^[a-z]+-\d', v) else v
    return bool(re.fullmatch(BUILD_VERSION, v))


#: A release with Temurin's build tail: `21.0.13+9`, `21.0.13.1+2.0.LTS`.
BUILD_VERSION = r'\d+(?:\.\d+)*(?:\+\d+(?:\.\d+)?(?:\.[Ll][Tt][Ss])?)?'


def _order(version: str) -> tuple:
    """Sort key: the release padded, THEN its build -- `17.0.21.1+2` is newer than `17.0.21+9`."""
    v = str(version or '')
    v = v.split('-', 1)[1] if re.match(r'^[a-z]+-\d', v) else v
    head, _, build = v.partition('+')
    nums = key(head)
    return _pad(nums, 6) + key(build)[:1]


def newest_first(versions) -> list:
    return sorted(set(versions), key=_order, reverse=True)


def _pad(nums: tuple, n: int = 3) -> tuple:
    return tuple(nums) + (0,) * max(0, n - len(nums))


def _bump(nums: tuple, at: int) -> tuple:
    """The first version past `nums` at precision `at`: (18, 2) at 0 -> (19,)."""
    return tuple(nums[:at]) + (nums[at] + 1,)


def _clause(op: str, text: str, npm: bool):
    """One comparison as `(lo, lo_inclusive, hi, hi_inclusive, not_eq)` over padded tuples."""
    parts = text.split('.')
    wild = next((i for i, p in enumerate(parts) if p in ('x', 'X', '*')), None)
    nums = tuple(int(p) for p in parts[:wild] if p.isdigit()) if wild is not None else ()
    if wild is None:
        nums = tuple(int(p) for p in parts)
    partial = wild is not None or (npm and len(nums) < 3)
    if not nums:
        return None if op in ('<', '!=') else ('any',)
    if op in ('', '=') and npm or op in ('==', '=', '') and wild is not None:
        if partial:
            return ('lo', nums, ('hi', _bump(nums, len(nums) - 1)))
        return ('eq', nums)
    if op in ('==', '===', '=', ''):
        return ('eq', nums)
    if op == '!=':
        return ('ne', nums, partial)
    if op == '^':
        at = next((i for i, n in enumerate(nums) if n), len(nums) - 1)
        return ('lo', nums, ('hi', _bump(nums, min(at, len(nums) - 1))))
    if op == '~':
        return ('lo', nums, ('hi', _bump(nums, 0 if len(nums) == 1 else 1)))
    if op in ('~=', '~>'):
        at = max(0, len(nums) - 2)
        return ('lo', nums, ('hi', _bump(nums, at)))
    if op == '>=':
        return ('lo', nums, None)
    if op == '>':
        return ('lo', _bump(nums, len(nums) - 1), None) if partial else ('gt', nums)
    if op == '<':
        return ('hi', nums)
    if op == '<=':
        return ('hi', _bump(nums, len(nums) - 1)) if partial else ('le', nums)
    return None


def _holds(c, v: tuple) -> bool:
    kind = c[0]
    if kind == 'any':
        return True
    if kind == 'eq':
        return _pad(v) == _pad(c[1]) if len(c[1]) <= 3 else v == c[1]
    if kind == 'ne':
        return v[: len(c[1])] != c[1] if c[2] else _pad(v) != _pad(c[1])
    if kind == 'lo':
        return _pad(v) >= _pad(c[1]) and (c[2] is None or _holds(c[2], v))
    if kind == 'gt':
        return _pad(v) > _pad(c[1])
    if kind == 'hi':
        return _pad(v) < _pad(c[1])
    if kind == 'le':
        return _pad(v) <= _pad(c[1])
    return False


def _clauses(alternative: str) -> list | None:
    alt = alternative.strip()
    hyphen = re.fullmatch(r'v?([\d.xX*]+)\s+-\s+v?([\d.xX*]+)', alt)
    if hyphen:
        return [('>=', hyphen.group(1)), ('<=', hyphen.group(2))]
    # `>= 18`, `~> 3.1`: an operator and its version may be spaced apart.
    alt = re.sub(r'(~>|~=|===|==|!=|>=|<=|>|<|\^|~|=)\s+', r'\1', alt)
    out = []
    for word in re.split(r'[,\s]+', alt):
        if not word:
            continue
        m = _CLAUSE.match(word)
        if not m:
            return None
        out.append((m.group(1) or '', m.group(2)))
    return out


def valid_range(spec: str) -> bool:
    spec = str(spec or '')
    if not spec.strip() or not RANGE_CHARS.match(spec):
        return False
    return all(_clauses(a) is not None for a in spec.split('||'))


def satisfies(spec: str, version: str, *, npm: bool = False) -> bool:
    """`version` (a release) is inside `spec`. `npm`: a bare or partial version is an x-range
    (`18` is any 18.x), as npm reads it; PEP 440 reads `==3.9` as 3.9.0 exactly."""
    v = key(version)
    if not v or not valid_range(spec):
        return False
    for alternative in str(spec).split('||'):
        cs = [_clause(op, text, npm) for op, text in _clauses(alternative) or []]
        if cs and all(c is not None and _holds(c, v) for c in cs):
            return True
    return False
