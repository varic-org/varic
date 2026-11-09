"""The screenshot rail: a build's crops reach the coding agent (EVIDENCE_THROUGH_PLAN §7).

The server composes the extension objective IMAGE-LINE-FREE on purpose (§5's multi-model
floor: it cannot know the harness, and some harnesses are image-blind). The
RUNNER owns both `RuntimeProfile` and the worktree, so the rail lives here:

  * gate — only for a claim carrying an envelope ticket (`EXT-…`) AND a worker whose
    runtime declares `images` (`RuntimeProfile.can('images')` — THE first consumer of
    that flag; claude, codex and Gemini on pi yes, a model on the project's own server no). An image-blind harness skips the FETCH
    entirely: no wasted transfer, no leak surface, and the text evidence is the floor.
  * fetch — the runner-token asset list (`/runner/extension-assets/?ticket_id=…`), then
    each crop's bytes, materialised under RUNNER-OWNED names:
    `<worktree>/.varic_record/marks/<key>.<ext>`, at most `MAX_TOTAL_BYTES` for the batch.
  * prompt — one block per envelope ticket, injected by `_worker_prompt` beside the
    objective (the ux_prefix precedent), naming each on-disk path.

⚠️ THE COMMIT GUARD IS NOT HERE, AND MUST EXIST: `.varic_record/` rides
`main._RUNNER_INJECTED_PATTERNS`, so `_protect_worktree` excludes it and
`_unstage_injected_artifacts` resets it if force-added — an image dropped in without
that registration is one `git add -A` away from a customer's PR, the leak class PR #451
spent nine review rounds closing. `test_mark_assets.py` pins the pattern's presence.

Every failure logs and proceeds textually — the floor is text. A sibling of main (see
`main._seam_module`); everything from main is reached as `main.<name>`.
"""

import os
import shutil
import sys

import requests

main = sys.modules['runner.main']

MARKS_DIR = os.path.join('.varic_record', 'marks')
MAX_TOTAL_BYTES = 16 * 1024 * 1024  # the whole batch's transfer budget

PROMPT_HEADER = 'MARK SCREENSHOTS (read them with your file tools before working the marks):'

_EXT_BY_TYPE = {
    'image/png': '.png',
    'image/jpeg': '.jpg',
    'image/webp': '.webp',
    'image/gif': '.gif',
}

# ticket id -> the rendered prompt block for this claim. Keyed on the envelope ticket id
# (`EXT-<build_id>`, globally unique), so concurrent run cells never collide and a
# re-claim overwrites its own entry; `prepare` clears the key up front so an
# image-blind re-run never inherits a stale block.
_PROMPT_BLOCKS: dict = {}


def prompt_block(ticket_id) -> str:
    """The screenshot lines `_worker_prompt` injects beside this ticket, or ''."""
    return _PROMPT_BLOCKS.get(str(ticket_id), '')


def _harness_sees_images(worker_model: str) -> bool:
    try:
        return main.runtime_for(worker_model).profile.can('images')
    except Exception as exc:
        print(f'[varic-runner] mark-assets: could not resolve runtime ({exc!r}).', flush=True)
        return False


def _safe_name(key: str, taken: set) -> str:
    base = ''.join(c if c.isalnum() or c in '._-' else '_' for c in str(key)) or 'mark'
    name, n = base, 1
    while name in taken:
        n += 1
        name = f'{base}-{n}'
    taken.add(name)
    return name


def _fetch_list(base_url: str, headers: dict, ticket_id: str) -> list:
    r = requests.get(
        f'{base_url}/api/devtools/runner/extension-assets/',
        params={'ticket_id': ticket_id},
        headers=headers,
        timeout=20,
    )
    if r.status_code != 200:
        print(
            f'[varic-runner] mark-assets: list HTTP {r.status_code} for {ticket_id} — '
            'proceeding on text evidence.',
            flush=True,
        )
        return []
    assets = (r.json() or {}).get('assets')
    return assets if isinstance(assets, list) else []


def _materialise(worktree_path: str, base_url: str, headers: dict, assets: list) -> list:
    """Download each crop into `<worktree>/.varic_record/marks/`, returning `(key, relpath)`
    pairs for what actually landed. Oversize (per the running total) is skipped with a
    log line, never fetched."""
    marks_dir = os.path.join(worktree_path, MARKS_DIR)
    os.makedirs(marks_dir, exist_ok=True)
    lines, taken, spent = [], set(), 0
    for asset in assets:
        if not isinstance(asset, dict):
            continue
        key = str(asset.get('key') or '')
        url = str(asset.get('url') or '')
        size = asset.get('size') if isinstance(asset.get('size'), int) else 0
        if not key or not url:
            continue
        if spent + size > MAX_TOTAL_BYTES:
            print(
                f'[varic-runner] mark-assets: skipping {asset.get("asset_id")} '
                f'({size}B) — the {MAX_TOTAL_BYTES}-byte batch budget is spent.',
                flush=True,
            )
            continue
        try:
            r = requests.get(f'{base_url}{url}', headers=headers, timeout=30)
        except requests.RequestException as exc:
            print(f'[varic-runner] mark-assets: fetch failed for {key}: {exc}', flush=True)
            continue
        if r.status_code != 200 or not r.content:
            print(
                f'[varic-runner] mark-assets: HTTP {r.status_code} for {key} — skipping.',
                flush=True,
            )
            continue
        if spent + len(r.content) > MAX_TOTAL_BYTES:
            print(
                f'[varic-runner] mark-assets: {key} larger than declared — over budget, skipping.',
                flush=True,
            )
            continue
        ext = _EXT_BY_TYPE.get(str(asset.get('media_type') or ''), '.img')
        filename = _safe_name(key, taken) + ext
        try:
            with open(os.path.join(marks_dir, filename), 'wb') as f:
                f.write(r.content)
        except OSError as exc:
            print(f'[varic-runner] mark-assets: could not write {filename}: {exc}', flush=True)
            continue
        spent += len(r.content)
        lines.append((key, f'{MARKS_DIR}/{filename}'))
    return lines


def prepare(worktree_path: str, ticket_ids, worker_model: str, base_url: str, headers) -> None:
    """The whole rail for one claim. Never raises; an image-blind harness or a
    non-envelope batch leaves everything untouched (no transfer, no files)."""
    envelopes = [str(t) for t in (ticket_ids or []) if str(t).startswith('EXT-')]
    for tid in envelopes:
        _PROMPT_BLOCKS.pop(tid, None)  # never inherit a previous claim's block
    if not envelopes:
        return
    try:
        if not _harness_sees_images(worker_model):
            print(
                '[varic-runner] mark-assets: harness is image-blind — the marks ride as '
                'text evidence only.',
                flush=True,
            )
            return
        for tid in envelopes:
            pairs = _materialise(
                worktree_path, base_url, headers, _fetch_list(base_url, headers, tid)
            )
            if not pairs:
                continue
            _PROMPT_BLOCKS[tid] = '\n'.join(
                [PROMPT_HEADER] + [f'  {key}: {path}' for key, path in pairs]
            )
            print(
                f'[varic-runner] mark-assets: {len(pairs)} screenshot(s) materialised '
                f'for {tid} under {MARKS_DIR}/.',
                flush=True,
            )
    except Exception as exc:
        print(
            f'[varic-runner] mark-assets: rail failed ({exc!r}) — proceeding on text evidence.',
            flush=True,
        )


def carry_into(src_root: str, dest_root: str) -> None:
    """Carry the run worktree's materialised marks into a per-ticket sub-worktree —
    `_carry_env_files_into`'s equivalent for the directory. A sub-worktree is a fresh
    checkout of TRACKED files, so without this the prompt would name paths that are
    only in the parent. The shared common `.git` already carries the exclude pin.
    Best-effort: a failed copy logs and the run proceeds textually."""
    src = os.path.join(src_root, MARKS_DIR)
    if not os.path.isdir(src):
        return
    try:
        shutil.copytree(src, os.path.join(dest_root, MARKS_DIR), dirs_exist_ok=True)
    except OSError as exc:
        print(
            f'[varic-runner] mark-assets: could not carry marks into the ticket worktree: {exc}',
            flush=True,
        )
