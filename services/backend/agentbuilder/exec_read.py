"""ReadExec — lifted out of run_builder.py (2026-08-21 file-size paydown).

Reaches run_builder-level helpers through `rb` (see rb_ns.py): the tests patch
names on the run_builder module, and a by-value import would freeze them at
import time and leave those patches invisible.
"""

from .agent_tools import (
    _TOOL_FILE_LIMIT,  # noqa: F401  (re-exported: read by the suite)
    MAX_TOOL_CALLS_PER_STEP,  # noqa: F401  (re-exported: read by the suite)
)

# Not `rb.NodeSpec`: a class body runs at import, where `rb` is a cycle.
from .contracts import NodeSpec
from .findings import (
    split_diff_by_file,
)
from .helpers import (
    _github_conn_id,
)
from .integrations.github import ADDRESSED, REPLY_MARK
from .llm import (
    _AGENT_DEFAULT_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _AGENT_REVIEW_DEFAULT,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _CLASSIFY_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _match_label,  # noqa: F401  (re-exported: the suite reaches it through this module)
)
from .rb_ns import rb


def _ours(comment) -> bool:
    body = comment.get('body') or ''
    return REPLY_MARK in body or body.startswith(ADDRESSED)


def _awaiting_reply(comments):
    """What a person said that this product has not answered: per thread, the comments
    after its own last reply (all of them where it never replied). GitHub lists oldest
    first. The thread pointer is spent here; the comment shape downstream is unchanged."""
    answered_at = {
        c.get('in_reply_to_id') or c.get('id'): i for i, c in enumerate(comments) if _ours(c)
    }
    return [
        {k: v for k, v in c.items() if k != 'in_reply_to_id'}
        for i, c in enumerate(comments)
        if i > answered_at.get(c.get('in_reply_to_id') or c.get('id'), -1)
    ]


class ReadExec:
    """Fetches real data via a connector (today: GitHub pr.diff + repo file). repo /
    PR number / path come from the node's config, falling back to the upstream input
    (e.g. a webhook trigger's PR payload) — so a PR-review flow auto-targets the PR
    that opened it. Unsupported reads pass the input through."""

    spec = NodeSpec(type='read')

    def __init__(self, project, github):
        self.project = project
        self.github = github  # (connection_id) -> GitHubConnector

    def _conn_id(self, ctx):
        return _github_conn_id(self.project, ctx)

    def run(self, ctx):
        integration = ctx.config.get('integration')
        capability = ctx.config.get('capability')
        inp = ctx.config.get('input') if isinstance(ctx.config.get('input'), dict) else {}
        if not capability:
            raise rb.NodeFailure(
                'this read step is not set up — it does not say what to read. Remove it and '
                'add it again from the step list. Nothing was read.',
                kind='infra',
            )
        if integration != 'github' or capability not in ('pr.diff', 'pr.comments', 'repo'):
            ctx.emit({'kind': 'skipped', 'reason': f'{capability} not executable yet'})
            return inp or {'value': ctx.config.get('input')}
        repo = (ctx.config.get('repo') or inp.get('repo') or '').strip()
        if not repo and capability in ('pr.diff', 'pr.comments'):
            # fall back to the project's connected repo so a manual.pr run needs
            # only a PR number (parity across the PR-targeting reads)
            repo = (getattr(self.project, 'github_repo', '') or '').strip()
        cid = self._conn_id(ctx)
        # A read that was genuinely ATTEMPTED and could not complete must FAIL, not return a
        # green DONE node carrying junk downstream (R12; the "not executable yet" passthrough
        # above is a different, DELIBERATE product state and stays). Local shipped this first
        # in #381 — note the inversion: normally backend is authoritative, here local is ahead
        # and this is the mirror. Keep the two in lockstep.
        connector = self.github(cid)
        if not (repo and connector):
            missing = 'a GitHub repo' if not repo else 'GitHub access'
            if capability in ('pr.diff', 'pr.comments'):
                raise rb.NodeFailure(
                    f'this read needs {missing} — connect this project to GitHub, or set a repo '
                    'on this step. Nothing was read.',
                    kind='infra',
                )
            ctx.emit({'kind': 'skipped', 'reason': 'read needs a GitHub connection and a repo'})
            return {'read': False, 'note': 'missing connection/repo'}
        if capability == 'pr.comments':
            return self._pr_comments(ctx, connector, repo, inp, cid)
        if capability == 'pr.diff':
            number = ctx.config.get('number') or inp.get('pr_number') or inp.get('number')
            if not number:
                # pr.comments already raises here; pr.diff was the odd one out.
                raise rb.NodeFailure(
                    'no PR number to review — run this workflow from a PR, or set a PR number '
                    'on this step. Nothing was read.',
                    kind='infra',
                )
            diff = connector.read_source('pr.diff', {'repo': repo, 'number': int(number)})
            if not (diff or '').strip():
                # An empty diff is not merely useless: AgentExec's review branch gates on
                # `if diff`, so '' silently DEMOTES the whole review to a free-form agent
                # rambling over nothing, and the gate then shows a checkpoint card instead of
                # findings. Scoped to pr.diff on purpose — _pr_comments' own diff fetch is a
                # secondary payload and is not touched.
                raise rb.NodeFailure(
                    f'PR #{int(number)} in {repo} has an empty diff — there is nothing to review.',
                    kind='infra',
                )
            ctx.emit(
                {
                    'kind': 'read',
                    'source': 'pr.diff',
                    'repo': repo,
                    'number': int(number),
                    'chars': len(diff or ''),
                }
            )
            out = {
                'diff': diff,
                'repo': repo,
                'number': int(number),
                'read_as': rb._posting_identity(self.project, cid),
            }
            # `files` is always present: the SOURCE decides what downstream repeats over —
            # iteration follows the data. Binding `{{ read.files }}` runs the next step
            # once per changed file; binding `{{ read }}` keeps the whole diff in one go.
            # Splitting is deterministic — a unified diff is already delimited — so no
            # model is involved. Without this, the seeded graph's `{{ read.files }}` is a
            # BindingError on this plane and the node fails.
            # (KEEP IN LOCKSTEP with orchestrator/workflow_engine.ReadExec.)
            files = split_diff_by_file(diff)
            out['files'] = [{**f, 'repo': repo, 'number': int(number)} for f in files]
            ctx.emit({'kind': 'diff_split', 'files': len(files)})
            return out
        path = (ctx.config.get('path') or '').strip()
        if not path:
            ctx.emit({'kind': 'skipped', 'reason': 'repo file read needs a path'})
            return {'read': False, 'note': 'missing path'}
        content = connector.read_source(
            'repo', {'repo': repo, 'path': path, 'ref': ctx.config.get('ref') or None}
        )
        ctx.emit(
            {
                'kind': 'read',
                'source': 'repo',
                'repo': repo,
                'path': path,
                'chars': len(content or ''),
            }
        )
        return {
            'content': content,
            'repo': repo,
            'path': path,
            'read_as': rb._posting_identity(self.project, cid),
        }

    def _pr_comments(self, ctx, connector, repo, inp, cid=None):
        """Fetch a PR's inline review comments + the metadata the fix flow needs.
        Closed/merged/fork/zero-comment PRs FAIL the node honestly (raise) — the
        fix workflow is meaningless without an open, same-repo, commented PR."""
        number = ctx.config.get('number') or inp.get('pr_number') or inp.get('number')
        if not number:
            raise ValueError(
                "pr.comments needs a PR number — pass {'pr_number': N} "
                'in the run payload or set one on the node'
            )
        number = int(number)
        meta = connector.client.get_pr_meta(repo, number)
        if meta.get('merged'):
            raise ValueError(f'PR #{number} is already merged — nothing to fix')
        if meta.get('state') != 'open':
            raise ValueError(
                f'PR #{number} is {meta.get("state")} — the fix workflow needs an open PR'
            )
        head = meta.get('head') or {}
        head_repo = (head.get('repo') or {}).get('full_name') or ''
        base_repo = ((meta.get('base') or {}).get('repo') or {}).get('full_name') or ''
        if head_repo and base_repo and head_repo.lower() != base_repo.lower():
            raise ValueError(
                f'PR #{number} head lives on a fork ({head_repo}) — '
                'cannot build a fix on a fork branch'
            )
        comments = connector.read_source('pr.comments', {'repo': repo, 'number': number})
        if not comments:
            raise ValueError(f'PR #{number} has no inline review comments — nothing to fix')
        # Single page, per_page=100 — a PR with more inline comments than that gets
        # its first 100 only. Flag it honestly (gate card + replies scope with it).
        truncated = len(comments) >= 100
        # A second run reads what the first one posted, and its own reply is not a review
        # comment: a thread it answered last is not waiting.
        fetched, comments = len(comments), _awaiting_reply(comments)
        if fetched > len(comments):
            ctx.emit({'kind': 'already_answered', 'left_out': fetched - len(comments)})
        if not comments:
            raise ValueError(
                f'PR #{number} has no review comment waiting for a reply — every thread '
                'already ends with a reply from this workflow. Nothing to fix.'
            )
        diff = connector.read_source('pr.diff', {'repo': repo, 'number': number})
        ctx.emit(
            {
                'kind': 'read',
                'source': 'pr.comments',
                'repo': repo,
                'number': number,
                'comments': len(comments),
                'truncated': truncated,
            }
        )
        return {
            'head_branch': head.get('ref'),
            'pr_number': number,
            'repo': repo,
            'pr_url': meta.get('html_url'),
            'comments': comments,
            'diff': diff,
            'comment_count': len(comments),
            'comments_truncated': truncated,
            'read_as': rb._posting_identity(self.project, cid),
        }
