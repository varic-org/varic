"""Seed the default review skills every project starts with, so the workflow
`review`/`agent` node has strong, ready-to-use instructions out of the box.

The data + get-or-create logic live in agentbuilder.default_skills (the API also
materializes them lazily per workspace via ensure_default_skills — this command
remains for backfills and for --refresh, which the lazy path deliberately never
does).

Idempotent per (workspace, name):
  python manage.py seed_skills                 # create missing defaults, every project's workspace
  python manage.py seed_skills --project-id 8  # one project's workspace
  python manage.py seed_skills --refresh       # also refresh bodies of UNEDITED defaults

`--refresh` re-writes the description, body AND declared shape of a default skill only
when it still holds a shipped version — the current one or any prior seed, either half
(`default_skills_legacy.py`) — so a user's own edits are never clobbered.
"""

from django.core.management.base import BaseCommand

from agentbuilder.default_skills import DEFAULT_SKILLS, ensure_default_skills, is_unedited
from agentbuilder.models import skills_for
from devtools.models import Project


class Command(BaseCommand):
    help = (
        'Seed the default review skills (PR / Security / Performance / Structure) for each project.'
    )

    def add_arguments(self, parser):
        parser.add_argument('--project-id', type=int, default=None)
        parser.add_argument(
            '--refresh',
            action='store_true',
            help='Also update the body/description of UNEDITED default skills to the current version.',
        )

    def handle(self, *args, **options):
        projects = Project.objects.all()
        if options['project_id']:
            projects = projects.filter(id=options['project_id'])

        created = refreshed = 0
        for project in projects:
            created += ensure_default_skills(project.workspace, project.owner, project)
            if options['refresh']:
                for s in DEFAULT_SKILLS:
                    skill = skills_for(project).filter(name=s['name']).first()
                    # THE DECLARED SHAPE IS PART OF THE REFRESH. It was not, and that
                    # made a shape upgrade unreachable: the row kept its old `returns`
                    # while its prose promised a field it no longer declared. Found when
                    # `headline` was added to the debug contract — the whole content of
                    # that lane's short reply.
                    shape = list(s.get('returns') or [])
                    already_current = (
                        skill is not None
                        and skill.body == s['body']
                        and skill.description == s['description']
                        and list(skill.returns or []) == shape
                    )
                    if skill and not already_current and is_unedited(skill, s):
                        skill.description, skill.body = s['description'], s['body']
                        skill.returns = shape
                        skill.save(update_fields=['description', 'body', 'returns'])
                        refreshed += 1
            self.stdout.write(f'  project {project.id} ({project.name}) seeded')
        summary = f'Done — {created} created'
        if options['refresh']:
            summary += f', {refreshed} refreshed'
        self.stdout.write(self.style.SUCCESS(summary + '.'))
