"""The project file tree: the filesystem walk, the git-ref listing, and the cache.

`build_file_tree` and its four private helpers, plus `_cap_and_cache` /
`_ref_file_tree` / `invalidate_file_tree_cache`. Everything the family binds is
reached through `prompts_ns.prompts` (see that module's docstring); `_UNSET` is the
one exception and is imported by value, because it is a default-argument sentinel
evaluated at import time whose whole meaning is object identity.
"""

import time
from pathlib import Path

from .ns import prompts
from .policy import _UNSET

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _get_project_root() -> Path:
    """Return the project root directory.

    In Docker, BASE_DIR resolves to /app (the volume mount root), and .claude
    is mounted directly at /app/.claude — so the root IS BASE_DIR.
    On the host, BASE_DIR resolves to <project>/backend, and .claude lives at
    <project>/.claude — so the root is BASE_DIR.parent.
    We detect which case we're in by checking where .claude actually lives.
    """
    try:
        from django.conf import settings

        base = Path(settings.BASE_DIR).resolve()
        if (base / '.claude').exists():
            return base
        if (base.parent / '.claude').exists():
            return base.parent
        return base
    except Exception:
        here = Path(__file__).resolve()
        candidate = here.parent
        for _ in range(5):
            candidate = candidate.parent
            if (candidate / '.claude').exists() or (candidate / 'frontend').exists():
                return candidate
        return here.parent.parent.parent


def _should_include_file(path: Path) -> bool:
    """Return True if the file should appear in the tree.

    Denylist-based (see fileclass.should_show_in_tree): source in any language,
    configs, and docs are shown; binary/media/compiled files and OS noise are
    hidden.
    """
    return prompts.should_show_in_tree(path)


def _build_tree_lines(root: Path) -> list[str]:
    """Walk *root* and return a list of indented tree lines.

    Directories whose entire subtree contains no shown files are omitted, so an
    assets/ folder of only images (or a genuinely empty dir) never renders as a
    misleading empty node — the ambiguity that let a reader conclude "src/ is
    empty" when it merely held file types the old whitelist dropped.
    """

    def _walk(directory: Path, prefix: str) -> list[str]:
        try:
            entries = sorted(directory.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))
        except (PermissionError, OSError):
            return []

        dirs = [e for e in entries if e.is_dir() and e.name not in prompts._EXCLUDED_DIRS]
        files = [e for e in entries if e.is_file() and prompts._should_include_file(e)]

        out: list[str] = []
        for d in dirs:
            sub = _walk(d, prefix + '    ')
            if sub:  # suppress directories with no shown files anywhere beneath
                out.append(f'{prefix}{d.name}/')
                out.extend(sub)

        for f in files:
            out.append(f'{prefix}{f.name}')

        return out

    # `./`, not the folder's name: a model reads `todo/` as a prefix every path must carry.
    return ['./'] + _walk(root, '    ')


def _tree_lines_from_paths(label: str, paths) -> list[str]:
    """The same indented tree, built from a flat path list instead of a filesystem walk.

    Used for the git-ref tree (`git ls-tree -r`), which is a list of paths and nothing else.
    Every rule the walk applies is applied here — `_EXCLUDED_DIRS`, `should_show_in_tree`,
    directories with no shown file beneath them omitted, the same sort order — because the
    tree is the model's map of the project, and a map drawn to different rules on a branch
    than in a checkout is a second source of "that file isn't there".
    """
    root: dict = {}
    for rel in paths:
        parts = [p for p in rel.split('/') if p and p != '.']
        if not parts or any(p in prompts._EXCLUDED_DIRS for p in parts[:-1]):
            continue
        if not prompts.should_show_in_tree(Path(parts[-1])):
            continue
        node = root
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node.setdefault('', []).append(parts[-1])

    def _render(node: dict, prefix: str) -> list[str]:
        out: list[str] = []
        for name in sorted((k for k in node if k != ''), key=str.lower):
            sub = _render(node[name], prefix + '    ')
            if sub:  # a directory holding no shown file anywhere beneath is omitted
                out.append(f'{prefix}{name}/')
                out.extend(sub)
        for name in sorted(node.get('', []), key=str.lower):
            out.append(f'{prefix}{name}')
        return out

    return [f'{label}/'] + _render(root, '    ')


# ---------------------------------------------------------------------------
# build_file_tree
# ---------------------------------------------------------------------------


def build_file_tree(project_root=_UNSET, scope=None) -> str:
    """Return an indented string representation of the project file tree.

    - Directories are suffixed with ``/``.
    - Noise directories (node_modules, .git, __pycache__, .next, build,
      .venv, vendor, target, etc.) are excluded.
    - Source files in ANY language, configs, and docs are included; binary and
      media files (images, fonts, archives, compiled artifacts) are excluded.
    - Directories with no shown files beneath them are omitted entirely.
    - Output is capped at ~2000 tokens (~8000 chars); a truncation note is
      appended when the cap is reached.
    - Result is cached for 1 hour, keyed per-root, so two projects never
      share a cached tree.

    Args:
        project_root: Override the project root. Pass an explicit ``None`` for a
            real project whose connected repo is unavailable — this yields the
            "no connected repository" tree, NOT varic contents. Omit entirely
            (tests / non-project contexts) to resolve to ``BASE_DIR``.
        scope: A ``refscope.ReadScope``. A non-worktree scope lists a git REF
            instead of the checkout, so a workstream chat's map of the project is the
            stream's branch. Fixing only the tools and leaving this alone would
            not have fixed the reported bug: a model whose file tree says
            ``src/firebase.ts`` is absent reasons from that and never reads it.

    Returns:
        A non-empty plain-text string.
    """
    if scope is not None and not scope.reads_worktree:
        return prompts._ref_file_tree(scope)

    # Explicit None: real project with no available repo. Do not fall back.
    if project_root is None:
        return prompts._NO_REPO_TREE

    root = prompts._get_project_root() if project_root is _UNSET else Path(project_root)
    cache_key = str(root)
    now = time.monotonic()

    # Return cached value if still fresh.
    cached = prompts._tree_cache.get(cache_key)
    if cached is not None and now < cached[0]:
        prompts.logger.debug('build_file_tree: returning cached result for %s', cache_key)
        return cached[1]

    prompts.logger.debug('build_file_tree: walking %s', root)

    return prompts._cap_and_cache(cache_key, prompts._build_tree_lines(root), now)


def _cap_and_cache(cache_key: str, lines: list, now: float) -> str:
    """Apply the ~2000-token cap and store the result. Shared by the walk and the ref
    listing so a branch's tree is bounded and labelled exactly as a checkout's is."""
    raw = '\n'.join(lines)

    truncated = False
    if len(raw) > prompts._MAX_CHARS:
        # Truncate at a line boundary to keep the tree readable.
        cut = raw.rfind('\n', 0, prompts._MAX_CHARS)
        if cut == -1:
            cut = prompts._MAX_CHARS
        raw = raw[:cut]
        truncated = True

    if truncated:
        raw += '\n\n[file tree truncated: output exceeded ~2000 tokens. Some files are not shown.]'

    prompts._tree_cache[cache_key] = (now + prompts._CACHE_TTL, raw)

    return raw


def _ref_file_tree(scope) -> str:
    """The file tree of a git ref — what is COMMITTED on the stream's branch.

    Cached under the ref's SHA, not its branch name: a sha names an immutable tree, so a
    branch that moves gets a new key instead of serving an hour-old listing of code the
    stream has since replaced. The unavailable state gets its own line rather than the
    generic no-repo tree — "this workstream has not committed anything yet" and "there is no
    repository here" are different answers.
    """
    if scope.state == scope.UNAVAILABLE:
        return (
            f'[branch `{scope.branch}` unavailable: {scope.detail} '
            f'No file list can be shown for this stream.]'
        )
    cache_key = f'ref:{scope.repo_path}:{scope.sha or scope.ref}'
    now = time.monotonic()
    cached = prompts._tree_cache.get(cache_key)
    if cached is not None and now < cached[0]:
        return cached[1]

    paths = prompts.refscope.tree_paths(scope)
    if paths is None:
        return (
            f'[branch `{scope.branch}` could not be listed: git failed to read its tree. '
            f'Use grep_code / read_file and say so if they fail too.]'
        )
    if not paths:
        return (
            f'[branch `{scope.branch}` has no files committed on it yet — this stream '
            f'has not produced any work.]'
        )
    return prompts._cap_and_cache(cache_key, prompts._tree_lines_from_paths('.', paths), now)


def invalidate_file_tree_cache() -> None:
    """Force the next call to build_file_tree() to regenerate the tree.

    Useful after major file changes (e.g. after a ticket run) to avoid
    surfacing stale context to the planning chat.
    """
    prompts._tree_cache.clear()
