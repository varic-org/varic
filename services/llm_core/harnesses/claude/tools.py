"""The tool BODIES the chat agent actually calls.

Split out of agent_sdk.py (500-line file-size ratchet). `_run_async` registers
in-process MCP tools whose handlers are these four functions — module-level ON
PURPOSE (see `_read_file_tool`): as closures inside `_run_async` they were
reachable only by booting a real SDK subprocess, and mutation testing showed the
gate stayed green when `path=` was dropped from the grep call.

Reporting (the log line, the live status pill) lives one file over in
sdk_status.py; this module calls into it and nothing comes back.
"""

import logging
import time

from ...tools import edit_file, grep_code, list_files, read_file_outcome
from ...tools.diff_text import DESCRIPTION as _DIFF_TOOL_DESCRIPTION  # noqa: F401  (re-export)
from ...tools.diff_text import PATCH_CHARS as _DIFF_PATCH_CHARS
from ...tools.diff_text import STALE as _DIFF_STALE
from ...tools.diff_text import summary_text as _diff_summary_text
from .status import (
    _emit_result_status,
    _log_tool_call,
    _pattern_fingerprint,
)

_log = logging.getLogger('orchestrator.agent_sdk')


def _read_file_tool(args: dict, project_root, on_result=None, scope=None) -> str:
    """`read_file` as the agent calls it. Module-level ON PURPOSE.

    These three used to be closures inside `_run_async`, reachable only by booting the
    real Agent SDK — so mutation testing showed the gate stayed GREEN when `path=` was
    deleted from the grep call and when the logging was deleted outright. A tool the
    model is TOLD about but that silently ignores the argument is the FB-33 shape
    exactly; it has to be testable without a subprocess.

    `on_result` (live chat pipe): called with ONE compact human line summarising the
    finished call — derived by _tool_result_status under the same FB-33 hygiene as
    the log line (never the pattern, never file contents). The verdict feeding it
    comes OUT-OF-BAND from read_file_outcome, never by sniffing the returned text:
    a successful read's text is raw file content, and a file that merely starts
    with marker vocabulary must not forge a false 'Could not read' pill.

    `scope` (refscope.ReadScope) is WHICH TREE this turn reads — a stream's branch, read out
    of git without a checkout, or the working folder. None keeps the working folder, so every
    non-stream caller is byte-identical."""
    started = time.monotonic()
    text, outcome = read_file_outcome(args.get('path', ''), project_root=project_root, scope=scope)
    _log_tool_call('read_file', {'path': args.get('path', '')}, text, started)
    _emit_result_status(on_result, 'read_file', args, text, started, outcome=outcome)
    return text


def _list_files_tool(args: dict, project_root, scope=None) -> str:
    """`list_files` as the agent calls it — the checkout half of the discovery pair.

    TAKES A `scope` AND REFUSES ONE. A branch-scoped turn (a stream's chat) reads FILES
    out of git, not out of the working folder, and a listing of the working folder beside
    reads of a branch is the exact mismatch `refscope` exists to prevent — the model would
    be handed a path that is not on the tree it can read. `refscope.tree_paths` /
    `dir_exists` are already there for whoever offers this tool to a stream; until then
    the honest answer is a refusal that names the reason, not a listing of the wrong tree.

    No `on_result`: the live status pill is chat's, and no chat turn is offered this tool
    (`permissions.allowed_tools(listing=…)` — a workflow step opts in by selecting the
    catalog row). The workflow trace still records the call, because the PreToolUse hook
    emits a status frame from the bare tool name for anything it allows.
    """
    started = time.monotonic()
    if scope is not None and not scope.reads_worktree:
        branch = scope.branch or scope.ref or 'this branch'
        return (
            f'[error] list_files cannot list branch `{branch}`; it only lists a working '
            f'checkout, and this turn reads a branch. Use grep_code to locate a file on '
            f'the branch instead — do NOT fall back to describing the working folder.'
        )
    text = list_files(args.get('path') or None, project_root=project_root)
    _log_tool_call('list_files', {'path': args.get('path', '')}, text, started)
    return text


def _grep_code_tool(args: dict, project_root, on_result=None, scope=None) -> str:
    """`grep_code` as the agent calls it — including the `path` scope (FB-33) and the
    branch `scope` (which tree, see _read_file_tool)."""
    started = time.monotonic()
    text = grep_code(
        args.get('pattern', ''),
        extension=args.get('extension') or None,
        project_root=project_root,
        path=args.get('path') or None,
        scope=scope,
    )
    _log_tool_call(
        'grep_code',
        {
            'pattern': _pattern_fingerprint(args.get('pattern', '')),
            'extension': args.get('extension') or '',
            'path': args.get('path') or '',
        },
        text,
        started,
    )
    _emit_result_status(on_result, 'grep_code', args, text, started)
    return text


def _edit_file_tool(args: dict, project_root) -> str:
    """`edit_file` as the agent calls it. search/replace ARE customer source — only
    their sizes are ever logged."""
    started = time.monotonic()
    text = edit_file(
        args.get('path', ''),
        args.get('search', ''),
        args.get('replace', ''),
        project_root=project_root,
    )
    _log_tool_call(
        'edit_file',
        {
            'path': args.get('path', ''),
            'search_chars': len(args.get('search', '') or ''),
            'replace_chars': len(args.get('replace', '') or ''),
        },
        text,
        started,
    )
    return text


# ── get_diff (chat modes v1 slice 3 — Review) ────────────────────────────────
#
# Review's object is a STREAM'S DIFF, and it arrives as a TOOL rather than as a prompt
# stuffed with patches. That is BUILDING_SMART_FEATURES R4 (give the agent tools, not
# handouts) plus the measured lesson behind it — a bigger context made answers WORSE. A
# 300-file stream costs one file list here; the model then reads only the patches it
# actually wants, and says which ones it read.
#
# The git plumbing is NOT re-implemented and nothing shells out: this calls the same
# stream_changes/file_patch the Changes pane serves, in-process, so the model and the pane
# can never describe two different diffs.

_DIFF_NO_CONTEXT = '[error] This turn has no workstream to review — get_diff is unavailable here.'


def _get_diff_tool(args: dict, ctx, on_result=None) -> str:
    """`get_diff` as the agent calls it. Module-level for the same reason read_file and
    grep_code are: a tool body reachable only by booting the real Agent SDK is a tool whose
    argument handling nothing tests (the FB-33 shape).

    `ctx` is the per-turn diff context AND the snapshot pin —
    `{repo_path, head_branch, base_branch, shipped, head_sha}`. The first successful call
    stamps `head_sha`, and every later call is answered against that stamp, so ONE REVIEW IS
    ONE SNAPSHOT. When the branch has moved underneath it, `file_patch` raises `StaleHead`;
    that becomes a readable result telling the model what happened — never an exception that
    kills a turn the user is watching, and never a patch from a tree the rest of the review
    does not describe."""
    from ...refscope import changes  # lazy: shells out to git

    started = time.monotonic()
    path = (args.get('path') or '').strip()
    if not ctx:
        _emit_result_status(
            on_result, 'get_diff', args, _DIFF_NO_CONTEXT, started, outcome={'kind': 'error'}
        )
        return _DIFF_NO_CONTEXT
    repo = ctx.get('repo_path') or ''
    refs = {
        'head_branch': ctx.get('head_branch') or '',
        'base_branch': ctx.get('base_branch') or '',
    }

    if path:
        try:
            # TWO SHAS, TWO JOBS. `head_sha` is EVIDENCE (it gates R145 — see below), and it
            # is set only on a real patch. `snapshot_sha` is the STALENESS PIN and is set
            # on any successful read: without it, a first call on a valid-but-unchanged
            # path left the pin empty, `file_patch`'s `if pinned and current != pinned`
            # became a no-op, and one review could mix two snapshots — against this tool's
            # own 'one review is one snapshot' rule. (PR #451 review 3)
            out = changes.file_patch(
                repo,
                path=path,
                head_sha=ctx.get('head_sha') or ctx.get('snapshot_sha') or '',
                **refs,
            )
        except changes.StaleHead as exc:
            text, outcome = _DIFF_STALE.format(sha=exc.head_sha[:12]), {'kind': 'stale'}
        except changes.ChangesUnavailable as exc:
            text, outcome = f'[error] {exc}', {'kind': 'error', 'path': path}
        else:
            body = out['patch'] or ''
            # STAMP ONLY ON A REAL PATCH — the twin of the same rule on the summary
            # branch, which was fixed and this one was not. `file_patch` SUCCEEDS with an
            # empty patch for any valid repo path that is not in the diff, so a review
            # whose only get_diff call was {'path': 'README.md'} (unchanged on the stream)
            # stamped the sha, read `[empty] …`, and then passed `read_the_diff()`. The
            # review fence was promoted on a turn that had read no changes at all —
            # exactly what R145's exit gate exists to refuse. (PR #451 review 2)
            # GUARDED, LIKE ITS TWIN AT THE SUMMARY BRANCH. `setdefault` fires exactly
            # once, so stamping a falsy sha does not merely fail to pin — it POISONS the
            # pin for the rest of the turn: `pinned` stays '', the `if pinned and …`
            # staleness comparison becomes a permanent no-op, and no later real read can
            # replace it. The summary branch guards this with `if current:`; this one did
            # not. That is the same head/snapshot asymmetry review 4 fixed, surviving on
            # the branch nobody looked at. (PR #451 review 5)
            patch_sha = out.get('head_sha') or ''
            if patch_sha:
                ctx.setdefault('snapshot_sha', patch_sha)
            if not ctx.get('head_sha') and patch_sha and body.strip():
                ctx['head_sha'] = patch_sha
            if len(body) > _DIFF_PATCH_CHARS:
                body = (
                    body[:_DIFF_PATCH_CHARS]
                    + '\n[truncated] This patch is longer than one tool result can '
                    'carry; the rest was not shown.\n'
                )
            text = (
                f'--- patch: {out["path"]} ({refs["base_branch"]}...{refs["head_branch"]}) '
                f'---\n{body}'
                if body
                else f'[empty] {out["path"]} has no textual patch in this diff (binary, or '
                f'unchanged between these two branches).'
            )
            outcome = {
                'kind': 'patch',
                'path': out['path'],
                'lines': len(body.splitlines()),
                'chars': len(body),
            }
        _log_tool_call('get_diff', {'path': path}, text, started)
        _emit_result_status(on_result, 'get_diff', args, text, started, outcome=outcome)
        return text

    out = changes.stream_changes(repo, shipped=bool(ctx.get('shipped')), **refs)
    # `snapshot_sha` is read here as well as `head_sha`: the patch branch sets it on any
    # successful read, and a summary call that follows one must compare against the SAME
    # pin or the staleness guard silently stops firing. Added to one branch and not its
    # twin in review 3 — the recurring shape on this branch. (PR #451 review 4)
    pinned = ctx.get('head_sha') or ctx.get('snapshot_sha')
    current = out.get('head_sha') or ''
    if pinned and current and current != pinned:
        text, outcome = _DIFF_STALE.format(sha=current[:12]), {'kind': 'stale'}
    else:
        # STAMP ONLY WHEN THE DIFF IS REAL. `read_the_diff` asks a single question —
        # `bool(diff_context['head_sha'])` — and its docstring says a stamped sha means
        # "the tool ran and returned real diff content". But `stream_changes` returns a
        # head sha for the `shipped`, `unavailable` and `empty` states too, so stamping
        # unconditionally made every one of them look like a read. A Review whose only
        # get_diff call came back '[empty] …' then passed R145's exit gate and shipped a
        # review of nothing. Reported on PR #451. `ready` is the only state that carries
        # changes; the stale-sha comparison above still uses `current` either way, so a
        # later real read still pins correctly.
        if current:
            ctx.setdefault('snapshot_sha', current)  # staleness pin: any real read
        if not ctx.get('head_sha') and current and out.get('state') == 'ready':
            ctx['head_sha'] = current  # evidence: only a ready diff
        text = _diff_summary_text(out)
        outcome = (
            {
                'kind': 'summary',
                'files': len(out.get('files') or []),
                'additions': out.get('additions', 0),
                'deletions': out.get('deletions', 0),
            }
            if out.get('state') == 'ready'
            else {'kind': 'none', 'state': out.get('state') or 'unavailable'}
        )
    _log_tool_call('get_diff', {'state': out.get('state', '')}, text, started)
    _emit_result_status(on_result, 'get_diff', args, text, started, outcome=outcome)
    return text
