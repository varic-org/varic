"""The inbound GitHub webhook: verify, match repo + PR action to a trigger, fire.

Lifted verbatim out of `api_workflow.py` (2026-08-22 file-size paydown).

`router` IS api_workflow.py's router, read once at module scope through the late-bound
view — api_workflow.py binds it before it imports this module, and the decorators below
stay byte-identical because of it. Importing this module is what REGISTERS these routes;
api_workflow.py imports the route modules last, and that import order is the registration
order. Everything else api_workflow defines is read as `aw.<name>` — one address per
helper, never a by-value import, so a test that patches `agentbuilder.api_workflow.<name>`
reaches the real call site.
"""

import hashlib
import hmac
import json
import os

from ninja.errors import HttpError

from core import background
from devtools.models import Project

from .api_workflow_ns import aw
from .models import WorkflowDefinition

router = aw.router


# --- GitHub webhook (PR events fire matching workflows) ----------------------

# GitHub PR `action` → the builder's trigger key.
_PR_ACTION_TRIGGER = {'opened': 'pr.opened', 'review_requested': 'pr.review_requested'}


def _verify_github_sig(body: bytes, header: str, secret: str) -> bool:
    if not header.startswith('sha256='):
        return False
    mac = hmac.new(secret.encode(), msg=body, digestmod=hashlib.sha256)
    return hmac.compare_digest('sha256=' + mac.hexdigest(), header)


def _trigger_key(definition) -> str | None:
    for n in definition.nodes:
        if n.get('type') == 'trigger':
            return ((n.get('config') or {}).get('cfg') or {}).get('trigger')
    return None


def _projects_for_repo(repo: str):
    """Live projects whose repo (`Project.github_repo`, the one record of it) matches the event
    repo. A GitHub connection binds no repo: it is the workspace's (R617)."""
    # An event with no repo matches NOTHING: `github_webhook` defaults a missing
    # `repository.full_name` to '', which would otherwise match every project with a blank
    # `github_repo` and fire their active workflows.
    if not (repo or '').strip():
        return set()
    return set(
        Project.objects.filter(github_repo__iexact=repo, deleted_at__isnull=True).values_list(
            'id', flat=True
        )
    )


@router.post('/webhook/github/', auth=None)
def github_webhook(request):
    """Receive GitHub webhooks and fire active workflows whose trigger matches the
    PR event + repo. Fail-closed signing: VARIC_GITHUB_WEBHOOK_SECRET is REQUIRED,
    matching the Slack hook. An inbound webhook starts a workflow run, and a run
    spends the operator's LLM budget, so an unsigned one is an anonymous spend
    trigger. The old "unset (dev) => accept with a warning" fallback meant every
    deployment that had not heard of the variable — it appears in no example env
    file — accepted unverified payloads by default.

    Param binding from the PR payload into node config is a follow-up; today the
    workflow fires with the payload available on the trigger node's output.
    """
    from .tasks import run_workflow_task

    secret = os.environ.get('VARIC_GITHUB_WEBHOOK_SECRET')
    if not secret:
        # Fail closed: refuse to serve at all rather than accept unsigned spend triggers.
        raise HttpError(503, 'GitHub webhooks not configured (signing secret unset)')
    if not aw._verify_github_sig(
        request.body, request.headers.get('X-Hub-Signature-256', ''), secret
    ):
        raise HttpError(401, 'invalid signature')

    if request.headers.get('X-GitHub-Event') != 'pull_request':
        return {'ok': True, 'ignored': 'not a pull_request event'}
    try:
        payload = json.loads(request.body or b'{}')
    except Exception:
        raise HttpError(400, 'invalid JSON body')

    trigger_key = aw._PR_ACTION_TRIGGER.get(payload.get('action'))
    if not trigger_key:
        return {'ok': True, 'ignored': f'action {payload.get("action")}'}

    repo = (payload.get('repository') or {}).get('full_name') or ''
    pr = payload.get('pull_request') or {}
    trigger_payload = {
        'via': 'github',
        'event': 'pull_request',
        'action': payload.get('action'),
        'repo': repo,
        'pr_number': pr.get('number'),
        'title': pr.get('title'),
        'branch': (pr.get('head') or {}).get('ref'),
    }

    fired = []
    proj_ids = aw._projects_for_repo(repo)
    for d in WorkflowDefinition.objects.filter(is_active=True, project_id__in=proj_ids):
        if aw._trigger_key(d) == trigger_key:
            background.submit(run_workflow_task, d.id, trigger_payload)
            fired.append(d.id)
    return {'ok': True, 'trigger': trigger_key, 'repo': repo, 'fired': fired}
