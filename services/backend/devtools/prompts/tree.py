"""`build_file_tree` — the walk, the per-root cache, and the ~8000-char cap.

The tree is a SUMMARY handed to a model as "the project", so what it omits is a
statement: a directory whose whole subtree holds no shown file is dropped rather
than rendered as a misleading empty node, and the deny set that decides the rest
lives in `prompts_policy` with the measurements that justify each entry.

Everything is reached through `prompts_ns.prompts`; `_UNSET` is the one exception —
a default-argument sentinel evaluated at IMPORT time whose semantics are identity,
so it comes by value from the LEAF.

Re-exported from `prompts`.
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

    In Docker, BASE_DIR resolves to /app, and the image carries .claude at
    /app/.claude — so the root IS BASE_DIR.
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


# ---------------------------------------------------------------------------
# build_file_tree
# ---------------------------------------------------------------------------


def build_file_tree(project_root=_UNSET) -> str:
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

    Returns:
        A non-empty plain-text string.
    """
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

    lines = prompts._build_tree_lines(root)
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


def invalidate_file_tree_cache() -> None:
    """Force the next call to build_file_tree() to regenerate the tree.

    Useful after major file changes (e.g. after a run changed the repo) to avoid
    surfacing stale context to the planning chat.
    """
    prompts._tree_cache.clear()
