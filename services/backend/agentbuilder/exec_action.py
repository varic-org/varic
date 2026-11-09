"""ActionExec — lifted out of run_builder.py (2026-08-21 file-size paydown).

Reaches run_builder-level helpers through `rb` (see rb_ns.py): the tests patch
names on the run_builder module, and a by-value import would freeze them at
import time and leave those patches invisible.
"""

from devtools import connection_scope

from . import exec_action_slack
from .agent_tools import (
    _TOOL_FILE_LIMIT,  # noqa: F401  (re-exported: read by the suite)
    MAX_TOOL_CALLS_PER_STEP,  # noqa: F401  (re-exported: read by the suite)
)

# Not `rb.NodeSpec`: a class body runs at import, where `rb` is a cycle.
from .contracts import NodeSpec
from .helpers import (
    _text_of,
)
from .integrations.github import ADDRESSED, GitHubMergeConflict
from .llm import (
    _AGENT_DEFAULT_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _AGENT_REVIEW_DEFAULT,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _CLASSIFY_MODEL,  # noqa: F401  (re-exported: read by api_workflow + the suite)
    _match_label,  # noqa: F401  (re-exported: the suite reaches it through this module)
)
from .rb_github import no_github_access
from .rb_ns import rb


class ActionExec:
    """Executes a real connector action when one is wired (today: GitHub
    `post_comment`, blast-radius reversible). Anything not wired yet logs a note
    and passes the input forward, so a mixed workflow still completes end-to-end.

    The action fires directly at its turn. A `gate` node placed before it provides
    human approval when the user wants it — the builder models that as a node, not
    an implicit step.
    """

    spec = NodeSpec(type='action')

    def __init__(self, project, github):
        self.project = project
        self.github = github  # (connection_id) -> GitHubConnector

    def run(self, ctx):
        integration = ctx.config.get('integration')
        capability = ctx.config.get('capability')
        if integration == 'github' and capability == 'post_comment':
            return self._github_comment(ctx)
        if integration == 'github' and capability == 'post_review':
            return self._github_review(ctx)
        if integration == 'github' and capability == 'land_fix':
            return self._github_land(ctx)
        if integration == 'github' and capability == 'reply_comment':
            return self._github_reply(ctx)
        if integration == 'slack' and capability == 'reply':
            return self._slack_reply(ctx)
        if integration == 'slack' and capability == 'react':
            return self._slack_react(ctx)
        ctx.emit({'kind': 'skipped', 'reason': f'{capability or "this action"} not executable yet'})
        inp = ctx.config.get('input')
        return inp if isinstance(inp, dict) else {'value': inp}

    def _github_review(self, ctx):
        """Post ONE GitHub review from upstream review findings — the explicit action
        node; the gate path (_approve_review_gate) aggregates exactly the same way on
        approval. Mirror of workflow_engine.ActionExec._github_review.

        This is a WRITE, and it used to resolve GitHub through its own
        `Connection.objects.filter(...).first()` — the same lookup `_approve_review_gate`
        was just moved off — and then return a GREEN `{'posted': False}` DONE node when
        that lookup came up empty. A correctly-configured project (credentials supplied at
        creation time, so they live in ProjectCredential and never in a Connection row)
        therefore posted NOTHING and reported success: the R12 defect this change set exists
        to kill, still live on the action node. Now it routes through `_github_connector`
        (which reads the project's own credential) and FAILS honestly when it cannot post.

        A missing repo falls back to the project's repo — cloud's `project.github_repo` is
        PER-PROJECT, so unlike the local Store's machine-global one it needs no ambiguity
        guard."""
        from .review import build_review

        inp = ctx.config.get('input') if isinstance(ctx.config.get('input'), dict) else {}
        cid = ctx.config.get('connection')
        repo = (
            ctx.config.get('repo')
            or inp.get('repo')
            or getattr(self.project, 'github_repo', '')
            or ''
        ).strip()
        number = ctx.config.get('number') or inp.get('number')
        if not (repo and number):
            raise rb.NodeFailure(
                'cannot post the review — there is no repo or PR number for '
                'it. Nothing was posted.',
                kind='infra',
            )
        connector = self.github(cid, posts_a_review=True)
        if connector is None:
            raise rb.NodeFailure(
                no_github_access(self.project, 'cannot post the review') + ' Then run this again.',
                kind='infra',
            )
        findings = rb._findings_from(inp.get('findings') or [])
        if not findings:
            # Never call GitHub with an empty review; say so where the UI can see it
            # (mirror of the local twin, and of AgentExec's clean-PR note).
            ctx.emit(
                {
                    'kind': 'action',
                    'integration': 'github',
                    'capability': 'post_review',
                    'posted': 0,
                    'note': 'no findings',
                }
            )
            return {
                'posted': False,
                'repo': repo,
                'number': int(number),
                'note': 'The review found no issues — nothing was posted.',
            }
        # The model's own summary becomes the review body — the overall verdict, with
        # any unanchorable finding filed under its own heading beneath it. Before this
        # it was dropped and the body was just the leftover bullets.
        payload = build_review(
            findings,
            inp.get('diff', '') or '',
            verdict=ctx.config.get('verdict'),
            header=(inp.get('summary') or '').strip(),
        )
        result = connector.execute_action(
            'post_review', {'repo': repo, 'number': int(number), **payload}
        )
        url = result.get('html_url') if isinstance(result, dict) else None
        ctx.emit(
            {'kind': 'action', 'integration': 'github', 'capability': 'post_review', 'url': url}
        )
        return {
            'posted': True,
            'url': url,
            'repo': repo,
            'number': int(number),
            'posted_as': rb._posting_identity(self.project, posts_a_review=True),
        }

    def _github_comment(self, ctx):
        """Post a comment on a PR/issue.

        This used to demand `connection` AND `repo` AND `number` all set explicitly on
        the node, and answer a miss with a GREEN `{'posted': False}` — the R12 defect
        the sibling `_github_review` was already fixed for, still live here. Two ways it
        bit: a project whose GitHub credentials live in ProjectCredential (supplied at
        creation time, so there is no Connection row at all) could never satisfy `cid`
        and silently posted nothing forever; and a node left on its blank defaults —
        the normal state, since repo/number are meant to come from the trigger — looked
        configured and reported success having thrown the comment away.

        Now it resolves like the review action: repo falls back to the upstream input
        then the project's own repo, the number falls back to the upstream/trigger
        payload, GitHub access routes through `_github_connector` (which reads the
        project credential when there is no Connection), and an unresolvable target
        FAILS the node instead of reporting a green success.
        """
        inp = ctx.config.get('input') if isinstance(ctx.config.get('input'), dict) else {}
        cid = ctx.config.get('connection')
        repo = (
            ctx.config.get('repo')
            or inp.get('repo')
            or getattr(self.project, 'github_repo', '')
            or ''
        ).strip()
        number = ctx.config.get('number') or inp.get('number') or inp.get('pr_number')
        if not (repo and number):
            raise rb.NodeFailure(
                'cannot post the comment — there is no repo or PR/issue number '
                'for it. Nothing was posted.',
                kind='infra',
            )
        # default body to the upstream output so "post the result" needs no config —
        # prefer a clean text field (agent output / file content) over raw JSON
        body = ctx.config.get('body') or _text_of(ctx.config.get('input')) or 'Workflow ran.'
        connector = self.github(cid, posts_a_review=True)
        if connector is None:
            raise rb.NodeFailure(
                no_github_access(self.project, 'cannot post the comment') + ' Then run this again.',
                kind='infra',
            )
        result = connector.execute_action(
            'post_comment', {'repo': repo, 'number': int(number), 'body': str(body)}
        )
        url = result.get('html_url') if isinstance(result, dict) else None
        ctx.emit(
            {'kind': 'action', 'integration': 'github', 'capability': 'post_comment', 'url': url}
        )
        return {
            'posted': True,
            'url': url,
            'repo': repo,
            'number': int(number),
            'posted_as': rb._posting_identity(self.project, cid, posts_a_review=True),
        }

    def _conn_id(self, need):
        # `enabled=True`: this reads the row directly rather than through
        # `credentials_core.resolve`, so a turned-off connection is skipped here or nowhere.
        # The refusal is the honest outcome — a step that cannot reach GitHub must fail by
        # name rather than act as some other identity.
        conn = connection_scope.first(self.project, 'github', enabled=True)
        if conn is None:
            raise ValueError(f'{need} needs a GitHub connection that is turned on')
        return str(conn.id)

    def _github_land(self, ctx):
        """Merge the staging branch into the PR head via the GitHub merge API — the
        ONLY path fix commits reach the PR branch. A conflict fails the node honestly
        (nothing landed, so the reply node downstream never runs)."""
        inp = ctx.config.get('input') if isinstance(ctx.config.get('input'), dict) else {}
        proposal = next(
            (p for p in (inp.get('proposals') or []) if p.get('kind') == 'fix_diff'), {}
        )
        p = proposal.get('params') or {}
        repo = (ctx.config.get('repo') or p.get('repo') or '').strip()
        head_branch = (ctx.config.get('head_branch') or p.get('head_branch') or '').strip()
        staging = (ctx.config.get('staging_branch') or p.get('staging_branch') or '').strip()
        pr_number = ctx.config.get('pr_number') or p.get('pr_number')
        if not (repo and head_branch and staging):
            raise ValueError(
                'land_fix needs the repo, PR head branch and staging branch '
                '(from the fix gate upstream)'
            )
        results = inp.get('results')
        if results is not None and not any(r.get('decision') == 'approved' for r in results):
            raise ValueError('the fix was not approved — nothing to land')
        cid = ctx.config.get('connection') or self._conn_id('land_fix')
        try:
            result = self.github(cid).execute_action(
                'land_fix',
                {
                    'repo': repo,
                    'base': head_branch,
                    'head': staging,
                    'message': f'Apply review fixes from {staging}',
                },
            )
        except GitHubMergeConflict:
            raise rb.NodeFailure(
                f'could not land the fix — {head_branch} moved since the fix '
                'was built (merge conflict). Nothing landed; re-run the workflow.',
                kind='delivery',
            )
        sha = (result or {}).get('sha')
        if not sha:
            # 204: the PR head already contains the staging branch — THIS run landed
            # nothing (typically the coding run produced zero commits). Failing here
            # keeps the reply node honest: replies never claim a fix that didn't land.
            raise rb.NodeFailure(
                f'nothing landed — {head_branch} already contains {staging} '
                '(no new commits to merge). No replies were sent.',
                kind='delivery',
            )
        ctx.emit(
            {'kind': 'action', 'integration': 'github', 'capability': 'land_fix', 'merge_sha': sha}
        )
        return {
            'landed': True,
            'merge_sha': sha,
            'repo': repo,
            'pr_number': pr_number,
            'head_branch': head_branch,
            'staging_branch': staging,
            'posted_as': rb._posting_identity(self.project, cid),
        }

    def _github_reply(self, ctx):
        """Threaded replies on inline comments. Two sources (node cfg `source`):
        - 'approved_proposals' (the invalid lane): post each reply the human
          approved on the upstream reply gate — only those, nothing else.
        - default 'landed_fix' (the fix lane): reply to the ADDRESSED comments
          (the classify step's non-invalid groups; all fetched when there is no
          classify) — only after a successful land (guarded here too, not just
          by order)."""
        if (ctx.config.get('source') or '') == 'approved_proposals':
            return self._reply_approved(ctx)
        inp = ctx.config.get('input') if isinstance(ctx.config.get('input'), dict) else {}
        if not inp.get('landed'):
            raise ValueError('no landed fix upstream — refusing to reply to review comments')
        fetch = next(
            (
                out
                for nr in ctx.run.node_runs.all()
                for out in rb._as_dicts(nr.outputs or {})
                if isinstance(out.get('comments'), list) and out.get('pr_number')
            ),
            None,
        )
        if not fetch:
            raise ValueError('no fetched review comments found on this run')
        comments = fetch['comments']
        classified = rb._classified_output(ctx.run)
        if classified is not None:
            comments = rb._addressed_items(classified)  # the fix addressed only these
        repo = inp.get('repo') or fetch.get('repo')
        pr_number = int(inp.get('pr_number') or fetch['pr_number'])
        link = fetch.get('pr_url') or f'https://github.com/{repo}/pull/{pr_number}'
        body = (ctx.config.get('body') or '').strip() or f'{ADDRESSED} — {link}'
        cid = ctx.config.get('connection') or self._conn_id('reply_comment')
        connector = self.github(cid, posts_a_review=True)
        replied, errors = 0, []
        for c in comments:
            comment_id = c.get('id')
            if not comment_id:
                continue
            try:
                connector.execute_action(
                    'reply_comment',
                    {'repo': repo, 'number': pr_number, 'comment_id': comment_id, 'body': body},
                )
                replied += 1
            except Exception as exc:
                errors.append(f'{comment_id}: {str(exc)[:120]}')
        if replied == 0 and comments:
            raise RuntimeError('all replies failed — ' + '; '.join(errors[:3]))
        ctx.emit(
            {
                'kind': 'action',
                'integration': 'github',
                'capability': 'reply_comment',
                'replied': replied,
                'failed': len(errors),
            }
        )
        return {
            'replied': replied,
            'failed': len(errors),
            'errors': errors,
            'landed': True,
            'repo': repo,
            'pr_number': pr_number,
            'posted_as': rb._posting_identity(self.project, cid, posts_a_review=True),
        }

    def _reply_approved(self, ctx):
        """Post ONLY the replies the human approved on the upstream reply gate.
        Zero approvals is a clean, honest no-op (the node completes, posts
        nothing) — the gate's per-item skip is the user's call, not a failure."""
        inp = ctx.config.get('input') if isinstance(ctx.config.get('input'), dict) else {}
        proposals = inp.get('proposals') or []
        results = inp.get('results') or []
        approved = {r.get('index') for r in results if r.get('decision') == 'approved'}
        to_post = [
            p
            for i, p in enumerate(proposals)
            if i in approved and p.get('kind') == 'reply_proposal'
        ]
        if not to_post:
            ctx.emit(
                {
                    'kind': 'action',
                    'integration': 'github',
                    'capability': 'reply_comment',
                    'replied': 0,
                    'note': 'no replies approved',
                }
            )
            return {
                'replied': 0,
                'failed': 0,
                'errors': [],
                'note': 'no replies approved — nothing posted',
            }
        cid = ctx.config.get('connection') or self._conn_id('reply_comment')
        connector = self.github(cid, posts_a_review=True)
        replied, errors = 0, []
        for p in to_post:
            params = p.get('params') or {}
            comment_id = params.get('comment_id')
            repo, pr_number = params.get('repo'), params.get('pr_number')
            if not (comment_id and repo and pr_number):
                errors.append(f'{comment_id}: missing repo/pr_number on the proposal')
                continue
            try:
                connector.execute_action(
                    'reply_comment',
                    {
                        'repo': repo,
                        'number': int(pr_number),
                        'comment_id': comment_id,
                        'body': p.get('reply') or '',
                    },
                )
                replied += 1
            except Exception as exc:
                errors.append(f'{comment_id}: {str(exc)[:120]}')
        if replied == 0:
            raise RuntimeError('all replies failed — ' + '; '.join(errors[:3]))
        ctx.emit(
            {
                'kind': 'action',
                'integration': 'github',
                'capability': 'reply_comment',
                'replied': replied,
                'failed': len(errors),
            }
        )
        return {
            'replied': replied,
            'failed': len(errors),
            'errors': errors,
            'posted_as': rb._posting_identity(self.project, cid, posts_a_review=True),
        }


# The Slack capabilities live in a sibling (500-line wall) and are bound on here, so
# `self._slack_reply(...)` keeps resolving and no call site or test address moves.
ActionExec._slack_reply = exec_action_slack._slack_reply
ActionExec._slack_react = exec_action_slack._slack_react
