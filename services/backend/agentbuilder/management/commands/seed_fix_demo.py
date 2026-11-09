"""Seed the "Fix PR comments" workflow definition (idempotent; safe to re-run).

The manual comment-fix flow: run it with a body {"trigger_payload": {"pr_number": N}}.
Fetch fails honestly on closed/merged/fork/zero-comment PRs. The GENERIC per-item
classify node (llm type, options invalid|critical|major|minor) labels each comment:
the three severity lanes converge on ONE coding fix built on a staging branch cut
from the PR head (delivery_base_branch bound to the fetched head; objective bound
to the classify groups, critical first) — the human gate shows the REAL fix diff,
approval lands it on the PR head and replies to the addressed comments. The
'invalid' group parks a reply gate with per-comment proposed replies (the
classifier's per-item reasons) — only the approved ones get posted. All non-empty
lanes run in one execution; an empty group's lane is skipped honestly.

    python manage.py seed_fix_demo
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from agentbuilder.default_workflows import _FIX_EDGES, _FIX_NODES
from agentbuilder.models import WorkflowDefinition
from devtools.models import Project

REPO = 'octocat/hello-world'

# The graph itself lives in default_workflows.py (_FIX_NODES/_FIX_EDGES) — it is
# the "Fix PR comments" default that materializes in every project. This command
# only seeds a demo copy on the demo project for a creds-free walkthrough.
_NODES = _FIX_NODES
_EDGES = _FIX_EDGES


class Command(BaseCommand):
    help = 'Seed the "Fix PR comments" workflow definition (idempotent).'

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

        d, _ = WorkflowDefinition.objects.get_or_create(
            owner=user,
            project=project,
            name='Fix PR comments (demo)',
            defaults={'nodes': _NODES, 'edges': _EDGES},
        )
        d.nodes, d.edges = _NODES, _EDGES
        d.save(update_fields=['nodes', 'edges'])

        self.stdout.write(
            self.style.SUCCESS(
                f'Fix-PR-comments demo ready — workflow "{d.name}" (#{d.id}) on project '
                f'#{project.id}. Run it with {{"trigger_payload": {{"pr_number": N}}}}.'
            )
        )
