import os
import re
import sys
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from devtools.models import DevToolsTicket, Project


def _split_frontmatter(text):
    """Return (frontmatter_block, body) or ('', text) if no --- delimiters."""
    if not text.startswith('---'):
        return '', text
    end = text.index('---', 3)
    frontmatter = text[3:end].strip()
    body = text[end + 3 :].strip()
    return frontmatter, body


def _parse_scalar(frontmatter, key):
    for line in frontmatter.splitlines():
        if line.startswith(f'{key}:'):
            return line[len(key) + 1 :].strip()
    return ''


def _parse_prerequisites(frontmatter):
    prereqs = []
    in_prereqs = False
    for line in frontmatter.splitlines():
        if line.startswith('prerequisites:'):
            in_prereqs = True
            continue
        if in_prereqs:
            if re.match(r'^\s+-\s+', line):
                # strip leading `- ` and any `: done` / `: blocked` suffix
                value = re.sub(r'^\s+-\s+', '', line)
                ticket_id = value.split(':')[0].strip()
                if ticket_id and ticket_id != '[]':
                    prereqs.append(ticket_id)
            elif line and not line[0].isspace():
                break
    return prereqs


def _parse_body_sections(body):
    """Parse ## sections from body. Returns dict keyed by lowercased header."""
    sections = {}
    current_header = None
    current_lines = []

    for line in body.splitlines():
        m = re.match(r'^##\s+(.+)$', line)
        if m:
            if current_header is not None:
                sections[current_header] = '\n'.join(current_lines).strip()
            current_header = m.group(1).strip().lower()
            current_lines = []
        else:
            current_lines.append(line)

    if current_header is not None:
        sections[current_header] = '\n'.join(current_lines).strip()

    return sections


def _parse_acceptance_criteria(section_text):
    items = []
    for line in section_text.splitlines():
        m = re.match(r'^-\s+\[[ x]\]\s+(.+)$', line)
        if m:
            items.append(m.group(1).strip())
    return items


class Command(BaseCommand):
    help = 'Seed DevToolsTicket rows from .claude/tickets/*.md, scoped to a project.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--project-id',
            type=int,
            required=True,
            help='ID of the Project to scope tickets to (required).',
        )

    def handle(self, *args, **options):
        project_id = options['project_id']

        try:
            project = Project.objects.get(pk=project_id)
        except Project.DoesNotExist:
            self.stderr.write(self.style.ERROR(f'Project with id={project_id} does not exist.'))
            sys.exit(1)

        claude_root = Path(os.environ.get('CLAUDE_ROOT', Path(settings.BASE_DIR) / '.claude'))

        n_tickets = self._seed_tickets(claude_root / 'tickets', project)

        self.stdout.write(
            self.style.SUCCESS(
                f'Seeded {n_tickets} tickets for project {project_id} ({project.name}).'
            )
        )

    def _seed_tickets(self, tickets_dir, project):
        count = 0
        for path in sorted(tickets_dir.glob('*.md')):
            if path.name == 'TEMPLATE.md':
                continue

            text = path.read_text(encoding='utf-8')
            frontmatter, body = _split_frontmatter(text)

            ticket_id = _parse_scalar(frontmatter, 'id')
            if not ticket_id:
                continue

            agent = _parse_scalar(frontmatter, 'agent')
            ticket_type = _parse_scalar(frontmatter, 'type')
            status = _parse_scalar(frontmatter, 'status')
            prerequisites = _parse_prerequisites(frontmatter)

            sections = _parse_body_sections(body)
            what_to_do = sections.get('what to do', '')
            notes = sections.get('notes', '')
            ac_text = sections.get('acceptance criteria', '')
            acceptance_criteria = _parse_acceptance_criteria(ac_text)

            DevToolsTicket.objects.update_or_create(
                id=ticket_id,
                defaults={
                    'agent': agent,
                    'type': ticket_type,
                    'status': status,
                    'prerequisites': prerequisites,
                    'what_to_do': what_to_do,
                    'acceptance_criteria': acceptance_criteria,
                    'notes': notes,
                    'owner': project.owner,
                    'project': project,
                },
            )
            count += 1
        return count
