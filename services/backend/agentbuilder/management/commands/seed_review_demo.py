"""Seed a clickable demo of the human-gated PR review, so the ReviewGate UI can be
seen locally with no GitHub token, no Anthropic key, and no live PR.

Creates (idempotent): a `demo` user (password `demo`), a project, the default
review skills, a PR-review WorkflowDefinition, and one PAUSED WorkflowRun whose
gate holds sample review findings. Log in as demo/demo, open the workflow → View
runs → open the paused run to see the per-finding cards + verdict selector.

    python manage.py seed_review_demo
"""

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.utils import timezone

from agentbuilder.models import NodeRun, WorkflowDefinition, WorkflowRun
from devtools.models import Project

REPO = 'octocat/hello-world'
PR = 42

# Sample findings — the same shape a real review node emits (body/path/line/severity).
_FINDINGS = [
    {
        'body': 'Share endpoint adds a collaborator without checking the list belongs to the caller — any user can share any list by id (IDOR). Gate on lst.owner == request.user before writing.',
        'path': 'views/lists.py',
        'line': 88,
        'severity': 'critical',
    },
    {
        'body': "Reads data['email'] directly — a payload without email raises KeyError and returns a 500. Validate the field and return 400.",
        'path': 'views/lists.py',
        'line': 103,
        'severity': 'warning',
    },
    {
        'body': 'No test covers the new share endpoint — the auth bug above would ship green. Add a test asserting a non-owner gets 403.',
        'path': None,
        'line': None,
        'severity': 'warning',
    },
    {
        'body': 'Sharing logic sits in the view; the file is past 400 lines and mixes I/O with rules. Move it into lists/service.py once tests exist.',
        'path': 'views/lists.py',
        'line': None,
        'severity': 'info',
    },
    {
        'body': 'Collaborators are loaded one query per member — an N+1 on lists with many people. Use prefetch_related.',
        'path': 'serializers.py',
        'line': 31,
        'severity': 'info',
    },
]

_DIFF = (
    '--- a/views/lists.py\n+++ b/views/lists.py\n'
    '@@ -86,3 +86,5 @@ def share_list(request, list_id):\n'
    ' def share_list(request, list_id):\n     data = json.loads(request.body)\n'
    '+    lst = List.objects.get(id=list_id)\n'
    '+    member = User.objects.get(email=data["email"])\n'
    '     return JsonResponse({"shared": True})\n'
)


def _nodes():
    """The demo graph. The agent node names its model like any other saved workflow —
    a demo that ships the blank field the product now rejects would demo the bug."""
    from agentbuilder.default_workflows import _nodes_for_seed

    return _nodes_for_seed(
        [
            {
                'id': 'start',
                'type': 'trigger',
                'config': {'cfg': {}},
                'data': {'label': 'PR opened'},
            },
            {
                'id': 'read',
                'type': 'read',
                'config': {'cfg': {'integration': 'github', 'capability': 'pr.diff'}},
                'data': {'label': 'Fetch PR diff'},
            },
            {
                'id': 'review',
                'type': 'agent',
                'config': {'cfg': {'skills': '[]'}},
                'data': {'label': 'Review the diff'},
            },
            {'id': 'gate', 'type': 'gate', 'config': {'cfg': {}}, 'data': {'label': 'Human gate'}},
        ]
    )


_EDGES = [
    {'source': 'start', 'target': 'read'},
    {'source': 'read', 'target': 'review'},
    {'source': 'review', 'target': 'gate'},
]


def _finding_proposal(f):
    loc = f'{f["path"]}:{f["line"]}' if f['path'] and f['line'] else (f['path'] or '')
    return {
        'integration': 'github',
        'capability': 'post_review',
        'kind': 'review_finding',
        'severity': f['severity'],
        'path': f['path'],
        'line': f['line'],
        'body': f['body'],
        'blast_radius': 'reversible',
        'summary': (f'{loc} — ' if loc else '') + f['body'][:140],
        'params': {'repo': REPO, 'number': PR},
    }


class Command(BaseCommand):
    help = 'Seed a clickable demo of the human-gated PR review (no creds needed).'

    def handle(self, *args, **options):
        User = get_user_model()
        user, _ = User.objects.get_or_create(
            username='demo', defaults={'is_staff': True, 'email': 'demo@varic.local'}
        )
        user.set_password('demo')
        user.save()

        project, _ = Project.objects.get_or_create(
            name='Demo · project-todo', owner=user, defaults={'github_repo': REPO}
        )

        call_command('seed_skills', '--project-id', str(project.id))

        nodes = _nodes()
        d, _ = WorkflowDefinition.objects.get_or_create(
            owner=user,
            project=project,
            name='PR review (demo)',
            defaults={'nodes': nodes, 'edges': _EDGES},
        )
        d.nodes, d.edges = nodes, _EDGES
        d.save(update_fields=['nodes', 'edges'])

        # One fresh PAUSED run each time, so the demo always has something to open.
        now = timezone.now()
        run = WorkflowRun.objects.create(
            owner=user,
            project=project,
            definition=d,
            spec={'nodes': nodes, 'edges': _EDGES},
            trigger_payload={'repo': REPO, 'pr_number': PR, 'via': 'demo'},
            status=WorkflowRun.Status.AWAITING_APPROVAL,
            started_at=now,
        )
        NodeRun.objects.create(
            run=run,
            node_id='start',
            node_type='trigger',
            status=NodeRun.Status.DONE,
            outputs={'repo': REPO, 'pr_number': PR},
            started_at=now,
            completed_at=now,
        )
        NodeRun.objects.create(
            run=run,
            node_id='read',
            node_type='read',
            status=NodeRun.Status.DONE,
            outputs={'diff': _DIFF, 'repo': REPO, 'number': PR},
            started_at=now,
            completed_at=now,
        )
        NodeRun.objects.create(
            run=run,
            node_id='review',
            node_type='agent',
            status=NodeRun.Status.DONE,
            outputs={
                'summary': 'Reviewed share-list endpoint — 1 blocker + 4 fixes.',
                'findings': _FINDINGS,
                'review': True,
                'diff': _DIFF,
                'repo': REPO,
                'number': PR,
            },
            started_at=now,
            completed_at=now,
        )
        NodeRun.objects.create(
            run=run,
            node_id='gate',
            node_type='gate',
            status=NodeRun.Status.AWAITING_APPROVAL,
            outputs={'proposals': [_finding_proposal(f) for f in _FINDINGS]},
            started_at=now,
        )

        self.stdout.write(
            self.style.SUCCESS(
                f'Demo ready — login demo/demo, project #{project.id}, '
                f'workflow "{d.name}", paused run #{run.id} (open it → review gate).'
            )
        )
