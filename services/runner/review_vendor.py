"""The owned tool loop for the runner's READ-ONLY review stages (premap + rulebook scan).

Why: on the codex dialect those stages are degraded — `tools='Read,Grep,Glob'` maps
onto nothing but `--sandbox read-only` (the names are dropped; runtime_codex.build_cmd)
and every codex call pins `project_doc_max_bytes=0` + `--ignore-rules`, so the stage
explores with a generic shell, blind to the repo's own instruction docs. This module is
the parity plan's answer for the "narrowed tool allowlist" cells: drive
llm_core.providers.vendor_tools.tool_round ourselves, with small jailed read tools rooted at the
runner's worktree — the runner owns the tree, so plain file tools, not refscope.

A stage whose model's provider is in vendor_complete.HTTP_VENDORS routes here (always
on); an Anthropic model keeps the CLI path. The credential is the runner's per-vendor key exactly
as run_model resolves it (never ambient — an empty key becomes tool_round's own
VendorRefused, which lands on the stage's normal failure surface).

Caps mirror what the claude path's file tools enforce (llm_core/tools/limits.py):
50 KB per read, 50 grep matches, 500-char match lines.
"""

import os
import re
import subprocess
import sys
import time

main = sys.modules['runner.main']

_READ_CAP_BYTES = 50 * 1024
_GREP_MAX_RESULTS = 50
_GREP_MAX_LINE_CHARS = 500
_GREP_MAX_FILE_BYTES = 2 * 1024 * 1024
_LIST_MAX_RESULTS = 200
_MAX_ROUNDS = 24
_SNIFF_BYTES = 8192

# Pruned from grep/list walks — the expensive, never-relevant trees. A small named
# subset of llm_core's deny set: the runner maps a single fresh worktree, not an
# operator machine, so the long tail of tool caches does not arise here.
_SKIP_DIRS = frozenset(
    {'.git', 'node_modules', '__pycache__', '.venv', 'dist', 'build', '.next', '.cache'}
)


def _vendor_complete():
    from llm_core import vendor_complete

    return vendor_complete


def lit_provider_for(model: str, creds: dict | None = None) -> str | None:
    """The provider name when this stage may run the owned HTTP loop, else None.

    None means the CLI path — on ANY doubt: llm_core absent from the deployment,
    uncataloged or Anthropic model (not in HTTP_VENDORS), an OpenAI model on a ChatGPT
    sign-in, which only the codex CLI can spend, or a gateway namespace's model."""
    try:
        vc = _vendor_complete()
    except ImportError:
        return None
    provider = main._catalog.provider_for(model)
    if provider == 'openai' and main.codex_auth_from(creds):
        return None
    if provider in main._catalog.NAMESPACES:
        return None  # a gateway's model has one route on the runner: `run_model`, on pi
    if provider in vc.HTTP_VENDORS:
        return provider
    return None


def _stage_key(provider: str, creds: dict | None) -> str:
    """The project's own key for `provider`, exactly as run_model resolves it per
    dialect — and NEVER the ambient environment (strip_foreign_credentials
    discipline: what we do not hand over, the vendor must not receive)."""
    if provider == 'openai':
        return main.openai_key_from(creds)
    if provider == 'anthropic':
        c = creds or {}
        if (c.get('auth_mode') or 'api_key') == 'subscription':
            return ''  # an OAuth token is not an API key; refuse rather than borrow
        return (c.get('anthropic_key') or '').strip()
    return main.provider_key_from(creds, provider)


# ─── The jailed read-only tools ──────────────────────────────────────────────


def _resolve(worktree: str, rel: str) -> str | None:
    """Containment: the realpath of worktree/rel, or None when it escapes the
    worktree (../, absolute paths, and symlinks pointing outside all land here)."""
    root = os.path.realpath(worktree)
    target = os.path.realpath(os.path.join(root, rel or '.'))
    if target == root or target.startswith(root + os.sep):
        return target
    return None


def _tool_read_file(worktree: str, path: str) -> str:
    full = _resolve(worktree, path)
    if full is None:
        return f'[refused] {path!r} is outside the worktree'
    try:
        with open(full, 'rb') as f:
            data = f.read(_READ_CAP_BYTES + 1)
    except OSError as exc:
        return f'[error] could not read {path!r}: {exc.strerror or exc}'
    if b'\x00' in data[:_SNIFF_BYTES]:
        return f'[refused] {path!r} looks binary'
    text = data[:_READ_CAP_BYTES].decode('utf-8', 'replace')
    if len(data) > _READ_CAP_BYTES:
        text += '\n[... truncated at 50 KB ...]'
    return text


def _grep_one_file(rx, root: str, full: str, hits: list) -> None:
    try:
        with open(full, 'rb') as f:
            data = f.read(_GREP_MAX_FILE_BYTES)
    except OSError:
        return
    if b'\x00' in data[:_SNIFF_BYTES]:
        return
    rel = os.path.relpath(full, root)
    for i, line in enumerate(data.decode('utf-8', 'replace').splitlines(), 1):
        if len(hits) >= _GREP_MAX_RESULTS:
            return
        if rx.search(line):
            hits.append(f'{rel}:{i}: {line[:_GREP_MAX_LINE_CHARS]}')


def _tool_grep(worktree: str, pattern: str, path: str = '') -> str:
    base = _resolve(worktree, path)
    if base is None:
        return f'[refused] {path!r} is outside the worktree'
    try:
        rx = re.compile(pattern)
    except re.error as exc:
        return f'[error] bad pattern: {exc}'
    root = os.path.realpath(worktree)
    hits = []
    if os.path.isfile(base):
        _grep_one_file(rx, root, base, hits)
    else:
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS)
            for fn in sorted(filenames):
                if len(hits) >= _GREP_MAX_RESULTS:
                    break
                full = os.path.join(dirpath, fn)
                if _resolve(worktree, os.path.relpath(full, root)) is None:
                    continue  # symlink out of the tree
                _grep_one_file(rx, root, full, hits)
            if len(hits) >= _GREP_MAX_RESULTS:
                break
    if not hits:
        return '[no matches]'
    out = '\n'.join(hits)
    if len(hits) >= _GREP_MAX_RESULTS:
        out += f'\n[... clipped at {_GREP_MAX_RESULTS} matches — narrow the pattern or path ...]'
    return out


def _tool_list_files(worktree: str, glob: str = '**/*') -> str:
    if '..' in (glob or '').split('/'):
        return f'[refused] {glob!r} is outside the worktree'
    from pathlib import Path

    root = Path(os.path.realpath(worktree))
    names = []
    try:
        for p in sorted(root.glob(glob or '**/*')):
            rel = p.relative_to(root)
            if any(part in _SKIP_DIRS for part in rel.parts):
                continue
            if p.is_file() and _resolve(worktree, str(rel)) is not None:
                names.append(str(rel))
                if len(names) >= _LIST_MAX_RESULTS:
                    names.append(f'[... clipped at {_LIST_MAX_RESULTS} files ...]')
                    break
    except (ValueError, OSError) as exc:
        return f'[error] bad glob {glob!r}: {exc}'
    return '\n'.join(names) or '[no files match]'


def worktree_tools() -> list:
    """Canonical Anthropic tool definitions — the Read/Grep/Glob the claude
    allowlist grants, spoken through vendor_tools' one shape."""
    return [
        {
            'name': 'read_file',
            'description': 'Read a text file from the worktree. Path is relative to the '
            'worktree root. Output is truncated at 50 KB.',
            'input_schema': {
                'type': 'object',
                'properties': {'path': {'type': 'string', 'description': 'Relative file path.'}},
                'required': ['path'],
            },
        },
        {
            'name': 'grep',
            'description': 'Search text files under the worktree with a Python regex. '
            'Returns up to 50 matching lines as path:line: text.',
            'input_schema': {
                'type': 'object',
                'properties': {
                    'pattern': {'type': 'string', 'description': 'Regex to search for.'},
                    'path': {
                        'type': 'string',
                        'description': 'Optional relative file or directory to narrow the search.',
                    },
                },
                'required': ['pattern'],
            },
        },
        {
            'name': 'list_files',
            'description': 'List files in the worktree matching a glob '
            "(e.g. 'src/**/*.ts'). Returns up to 200 relative paths.",
            'input_schema': {
                'type': 'object',
                'properties': {
                    'glob': {'type': 'string', 'description': "Glob pattern; default '**/*'."}
                },
            },
        },
    ]


def _run_tool(worktree: str, name: str, args: dict) -> str:
    args = args if isinstance(args, dict) else {}
    if name == 'read_file':
        return _tool_read_file(worktree, str(args.get('path') or ''))
    if name == 'grep':
        return _tool_grep(worktree, str(args.get('pattern') or ''), str(args.get('path') or ''))
    if name == 'list_files':
        return _tool_list_files(worktree, str(args.get('glob') or '**/*'))
    return f'[error] unknown tool {name!r} — only read_file, grep and list_files exist here'


# ─── The loop ────────────────────────────────────────────────────────────────


def run_readonly_stage(
    prompt: str, model: str, provider: str, worktree: str, creds: dict | None, timeout: float
) -> tuple:
    """Drive tool_round to completion over the jailed read tools. Returns
    (assistant_text, cost_usd_or_None); raises VendorRefused (no/bad credential,
    vendor error) or subprocess.TimeoutExpired (deadline), both of which the
    stages' existing failure surfaces already speak."""
    from llm_core import budget, provider_target
    from llm_core import vendor_tools as vt
    from llm_core.providers import base

    api_key, base_url, window = _stage_key(provider, creds), None, budget.window_for(model)
    # A job token or team pass is good only at Varic's proxy: `llm_core` sends it nowhere else.
    urls = (creds or {}).get('llm_base_urls') or {}
    base.allow_relays({v: re.sub(r'/v1(beta)?$', '', u) for v, u in urls.items()})
    if provider_target.is_per_project(provider):
        # The project's own server, as the claim handed it over (or Varic's relay on a box).
        server = (creds or {}).get('endpoint') or {}
        base_url, api_key = provider_target.resolve(
            provider,
            '',
            base_url=server.get('base_url') or '',
            token=server.get('token') or '',
            wire=server.get('wire') or '',
            # The project's plane, as `/runner/credentials/` hands it over; unsaid is cloud,
            # the stricter of the two.
            execution_mode=server.get('execution_mode') or 'cloud',
            needs_tools=True,
        )
        window = (server.get('windows') or {}).get(model.removeprefix('endpoint/')) or None
    tools = worktree_tools()
    messages = [{'role': 'user', 'content': prompt}]
    deadline = time.monotonic() + timeout
    texts, asked = [], False
    usage = {'input_tokens': 0, 'output_tokens': 0, 'cache_read': 0, 'cache_write': 0}
    billed = 0  # USD the vendor reported billing, summed; None once a round did not
    for _ in range(_MAX_ROUNDS):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(f'vendor {provider} read-only loop', timeout)
        # Derived, not 8192 (the plan's fifth loop): the model's window (the catalog's, or
        # what the connect measured on the user's server), the prompt so far subtracted.
        max_tokens, _ = budget.budget_for(window, budget.estimate(messages, tools))
        res = vt.tool_round(
            provider,
            model,
            api_key,
            messages,
            tools,
            max_tokens=max_tokens,
            timeout=remaining,
            base_url=base_url,
        )
        # `derive_cost_usd` reads the codex shape: `input_tokens` is the TOTAL and the
        # cache read a subset of it. The wire's own `input_tokens` is the uncached
        # remainder, so the cache counts (None where a wire has none) fold in here.
        read, write = res.cache_read or 0, res.cache_write or 0
        usage['input_tokens'] += res.input_tokens + read + write
        usage['cache_read'] += read
        usage['cache_write'] += write
        usage['output_tokens'] += res.output_tokens
        cost = getattr(res, 'cost', None)
        billed = None if billed is None or cost is None else billed + cost
        if res.text:
            texts.append(res.text)
        if vt.wrote_nothing(res):
            # A thinker that stopped before a word: asked once, then refused, never ''.
            if asked:
                raise vt.nothing_returned(provider)
            asked = True
            vt.ask_for_the_answer(messages)
            continue
        if not res.tool_calls:
            break
        messages.append(vt.assistant_blocks(res))
        messages.append(
            vt.tool_results_message(
                [(c['id'], _run_tool(worktree, c['name'], c['input'])) for c in res.tool_calls]
            )
        )
    # else: rounds exhausted — fail-soft with whatever prose exists, like the CLI path.
    cost = main._rt_codex.derive_cost_usd(model, usage)
    # No catalog price: what the vendor billed. Never for a model on the user's own server,
    # which costs Varic nothing whatever it reports (`pricing.compute_cost_usd`'s rule).
    if cost is None and billed is not None and not model.startswith('endpoint/'):
        cost = round(billed, 8)
    return '\n'.join(texts).strip(), cost
