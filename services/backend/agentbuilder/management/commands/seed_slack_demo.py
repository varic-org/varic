"""DEPRECATED (2026-12-11) — "varic in Slack" is superseded by the Slack helper agent.

The workflow is no longer a default: it never auto-materializes, a materialized row is
hidden from the Workflows list and never claims a mention. This command still writes it
(`include_deprecated=True`) for two cases until the seed is removed:

- `--project N` — materialize it onto a specific project now (e.g. the Demo project)
  without waiting for a list view or a mention.
- `--resync` — roll an improved template out to EXISTING rows (overwrites the graph
  in place; never flips the user's Active toggle). Without `--project`, `--resync`
  updates every project's default.

    python manage.py seed_slack_demo --project 14
    python manage.py seed_slack_demo --resync            # re-sync all projects
"""

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand

from agentbuilder.default_workflows import SLACK_MENTION_KEY, ensure_default_workflows
from agentbuilder.models import WorkflowDefinition
from devtools.models import Project


class Command(BaseCommand):
    help = 'DEPRECATED: materialize / re-sync the "varic in Slack" workflow.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--project',
            type=int,
            default=None,
            help='Project id to materialize onto (default: the Demo project).',
        )
        parser.add_argument(
            '--resync',
            action='store_true',
            help='Overwrite existing default rows from the code template.',
        )

    def handle(self, *args, **options):
        resync = options.get('resync')
        if options.get('project'):
            projects = [Project.objects.get(id=options['project'])]
        elif resync:
            # re-sync every project that already has the default
            ids = (
                WorkflowDefinition.objects.filter(
                    kind=WorkflowDefinition.Kind.DEFAULT, seed_key=SLACK_MENTION_KEY
                )
                .values_list('project_id', flat=True)
                .distinct()
            )
            projects = list(Project.objects.filter(id__in=list(ids)))
        else:
            User = get_user_model()
            owner, _ = User.objects.get_or_create(
                username='demo', defaults={'is_staff': True, 'email': 'demo@varic.local'}
            )
            projects = [Project.objects.get_or_create(name='Demo · project-todo', owner=owner)[0]]

        for project in projects:
            defaults = ensure_default_workflows(project, resync=resync, include_deprecated=True)
            for d in defaults:
                self.stdout.write(
                    self.style.SUCCESS(
                        f'{"Re-synced" if resync else "Ready"} default workflow "{d.name}" '
                        f'(#{d.id}, kind={d.kind}, active={d.is_active}, deletable={d.deletable}) '
                        f'on project #{project.id}.'
                    )
                )
