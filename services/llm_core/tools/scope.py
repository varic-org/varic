"""What a search is allowed to look at: the extension filter and the `path` scope.

`_normalise_extensions` is the FB-33 fix — an argument this module cannot understand
searches MORE, never less, so a filter can never be the reason a match went
unreported — and `_matches_extension` is the `endswith` test that pairs with it
(`Path.suffix` is the last dotted component only, which lost `.d.ts`).
`_resolve_search_scope` turns the optional `path` into a contained search root, and
every refusal is a returnable STRING because the caller is a model, not a stack trace.

Re-exported from `tools`; reaches back through `tools_ns.tools`.
"""

import re
from pathlib import Path

from .ns import tools

# ---------------------------------------------------------------------------
# grep_code
# ---------------------------------------------------------------------------

#: Extension arguments that mean "search everything". A model reaching for "all files" writes
#: one of these, and every one of them used to be turned into a literal suffix that no file can
#: have — so the search reported `[no matches]` for text that was right there.
_ANY_EXTENSION = frozenset({'*', '.*', '*.*', '.', 'all', 'any', '*all*'})

#: What an extension may look like once the globbing is stripped off. Deliberately narrow:
#: anything that fails this is not an extension, and the ONLY safe response to "not an
#: extension" is to widen (search everything) rather than narrow to a suffix no file has.
_EXT_SHAPE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._+-]{0,15}$')


def _normalise_extensions(extension):
    """The `extension` argument as a set of lowercase filename ENDINGS, or None for "no filter".

    WHY THIS IS NOT A ONE-LINER. The original normalisation was
    `ext if ext.startswith('.') else f'.{ext}'` compared with `Path.suffix`, which is correct
    for exactly two spellings (`tsx`, `.tsx`) and silently wrong for every other form a model
    actually emits. Measured against a file that DID contain the pattern, 9 of 13 plausible
    arguments returned `[no matches] … not found in the codebase.`:

        '*' '.*' '*.*' ''            — "search everything" became the suffix '.*'
        '*.tsx'                      — the ordinary glob became '.*.tsx'
        'ts,tsx' '*.ts,*.tsx' '{ts,tsx}' — a list became one impossible suffix
        'tsx '                       — a trailing space became '.tsx '

    ROUND TWO (adversarial review of the FB-33 fix, which is why this now returns ENDINGS and
    the caller matches with `endswith` instead of `Path.suffix`): `Path.suffix` is only the
    LAST dotted component, so `.d.ts` — a perfectly ordinary answer to "which files?" —
    matched nothing and reported `scanned 0 file(s)`. That is FB-33 reproduced inside the fix
    for FB-33. Also handled here: a non-string argument (a model may send a JSON list), `'..'`,
    a 200-character string, and `'ts,*'` — a wildcard ITEM widens the whole filter, because a
    list containing "everything" means everything. An item this function cannot read widens it
    too, rather than dropping the item and silently narrowing the request.

    NOT an example of this working: `tar.gz`. It normalises correctly, but `.gz` is in
    fileclass.BINARY_EXTENSIONS, so `archive.tar.gz` is never searched whatever you pass —
    the round-2 review caught this docstring citing it as proof. `bundle.tar.gz.txt` is the
    honest multi-dot case, and the test uses that.

    The invariant, in one line: an argument this function cannot understand searches MORE, never
    less. A filter can never be the reason a match went unreported.
    """
    if extension is None:
        return None
    # A model that means "these types" may well send a list; joining is what it meant.
    if isinstance(extension, (list, tuple, set, frozenset)):
        raw = ','.join(str(item) for item in extension)
    else:
        raw = str(extension)
    raw = raw.strip().strip('{}[]()').strip()
    if not raw or raw.lower() in tools._ANY_EXTENSION:
        return None
    out = set()
    for piece in raw.split(','):
        part = piece.strip().strip('\'"').strip()
        if not part:
            continue  # an empty item in a list contributes nothing
        bare = part.strip('*.').strip()  # '*.tsx' / '.tsx' / 'tsx' / '.d.ts' → 'tsx', 'd.ts'
        if not bare or bare.lower() in tools._ANY_EXTENSION:
            return None  # a wildcard ITEM widens the whole filter
        if not tools._EXT_SHAPE.match(bare):
            # An item we cannot read widens the WHOLE filter, exactly as it does when it
            # arrives alone. Dropping it and keeping the rest was a silent narrowing:
            # 'py,verylongextensionname' searched only .py and said nothing about the
            # half of the request it had thrown away — which is this module's own
            # invariant violated inside the fix that states it.
            return None
        out.add('.' + bare.lower())
    return out or None  # nothing usable ⇒ no filter, never an impossible one


def _matches_extension(filename: str, ext_filter) -> bool:
    """Filename ending test. `endswith`, NOT `Path.suffix` — see _normalise_extensions."""
    if ext_filter is None:
        return True
    lowered = filename.lower()
    return any(lowered.endswith(ending) for ending in ext_filter)


#: What to say when `path` names nothing. Parameterised because `list_files` shares this
#: resolver and grep's tail ("not evidence about the pattern") is nonsense from a tool that
#: has no pattern — and a refusal a model cannot act on is the FB-33 shape again. The
#: default keeps every grep message byte-identical.
_ABSENT_HINT_SEARCH = (
    'Omit `path` to search the whole project, or check the spelling — this is not '
    'evidence about the pattern.'
)
_ABSENT_HINT_LIST = (
    'Omit `path` to list from the top of the repository, or check the spelling — this is '
    'not evidence about what the repository does or does not contain.'
)


#: A project its agent also knows at another path -- a setup cage's `/work/app`, where its
#: commands run -- as `{root: alias}`. A read of `<alias>/x` is a read of `x`.
ALIASES: dict = {}


def unalias(root, path):
    """`path` with the project's alias (`ALIASES`) taken off, else unchanged."""
    alias = ALIASES.get(str(root))
    raw = str(path or '').strip()
    if alias and (raw == alias or raw.startswith(alias + '/')):
        return raw[len(alias) :].lstrip('/') or '.'
    return path


def _resolve_search_scope(root: Path, path: str | None, absent_hint=None):
    """`(search_root, label, error)` for the optional `path` argument.

    `error` is a returnable STRING (never an exception) — a model that mistypes a
    subdirectory must get a sentence it can act on, not a 500. Symlinks are resolved
    BEFORE the containment check, so `path='link-to-etc'` cannot walk out of the repo.

    Catches bare `Exception`, not `OSError`: `Path.resolve()` raises ValueError on an
    embedded NUL byte, and on the cloud plane an exception escaping here is a 500 for
    the user's whole chat turn. read_file has always caught broadly here; this is the
    same contract, and the docstring above promises it.
    """
    # ALWAYS resolved, even for the default scope: the walk and the relative_to that
    # formats every result line must agree, or a symlinked root (macOS /var →
    # /private/var) makes relative_to raise and every match is silently dropped.
    path = unalias(root, path)
    root = root.resolve()
    if path is None or not str(path).strip() or str(path).strip() in ('.', './'):
        return root, '.', None
    raw = str(path).strip()
    try:
        scope = (root / raw).resolve()
    except Exception as exc:  # noqa: BLE001 — every refusal is a STRING, always
        return None, raw, f"[error] Could not resolve path '{tools._safe_echo(raw)}': {exc}"
    try:
        rel = scope.relative_to(root)
    except ValueError:
        return (
            None,
            raw,
            (
                f"[error] Path '{tools._safe_echo(raw)}' escapes the project root and is not allowed. "
                f"Give a subdirectory of the project, e.g. 'frontend' or 'src/components'."
            ),
        )
    try:
        exists, is_dir = scope.exists(), scope.is_dir()
    except OSError as exc:
        return None, raw, f"[error] Could not read path '{tools._safe_echo(raw)}': {exc}"
    if not exists:
        hint = absent_hint or tools._ABSENT_HINT_SEARCH
        return (
            None,
            raw,
            f"[error] No directory '{tools._safe_echo(raw)}' in the project. {hint}",
        )
    if not is_dir:
        return (
            None,
            raw,
            (
                f"[error] `path` must be a directory; '{tools._safe_echo(raw)}' is a file. "
                f'Use read_file to read it, or pass its parent directory.'
            ),
        )
    return scope, (str(rel) or '.'), None
