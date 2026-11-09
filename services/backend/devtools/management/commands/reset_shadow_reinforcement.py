"""Clear reinforcement bookkeeping written by shadow/off runs (ReasoningBank).

Until the shadow guard landed in `runner_lessons_capture`, a project in mode
`shadow` (the DEFAULT for cloud projects) had its recalled-but-NEVER-INJECTED
lesson ids threaded into decay and credit_helped — so `confidence`, `miss_count`
and `helped_count` on those rows record outcomes the lessons could not have
influenced. That is not noise, it is contamination of the very data shadow mode
exists to collect.

Run ONCE per environment after deploying the guard, so the discontinuity in the
numbers has a single attributable cause. For every project whose
`effective_reasoningbank_mode()` is not `on`:

  • helped_count / miss_count → 0
  • confidence               → the capture default (lessons_core.DEFAULT_CONFIDENCE,
                               the same value ProjectLesson.confidence defaults to)

`hit_count` / `last_used_at` are deliberately NOT touched: those are RECALL-side
counters, and recall genuinely ran in shadow — they remain true. Rows already
RETIRED by bogus decay keep their status (silently reviving lessons a human may
have since acted on would be a second unattributable change); they are reported
separately so the operator can decide.
"""

from django.core.management.base import BaseCommand
from django.db import transaction

from devtools.models import Project, ProjectLesson
from lessons_core import DEFAULT_CONFIDENCE


class Command(BaseCommand):
    help = 'Reset ReasoningBank reinforcement counters on projects not in mode `on` (post-shadow-guard cleanup).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report the per-project counts without writing.',
        )

    def handle(self, *args, **options):
        dry_run = options['dry_run']
        prefix = '[dry-run] ' if dry_run else ''
        projects_touched = rows_reset = rows_retired = skipped = 0

        for project in Project.objects.all().order_by('id'):
            mode = project.effective_reasoningbank_mode()
            if mode == 'on':
                skipped += 1
                continue

            rows = ProjectLesson.objects.filter(project=project)
            total = rows.count()
            if total == 0:
                continue

            retired = rows.filter(status=ProjectLesson.LessonStatus.RETIRED).count()
            # Rows already at the capture default with zeroed counters were never
            # reinforced — report only what actually changes.
            dirty = rows.exclude(
                helped_count=0, miss_count=0, confidence=DEFAULT_CONFIDENCE
            ).count()

            if not dry_run:
                with transaction.atomic():
                    rows.update(helped_count=0, miss_count=0, confidence=DEFAULT_CONFIDENCE)

            projects_touched += 1
            rows_reset += dirty
            rows_retired += retired
            self.stdout.write(
                f'{prefix}project={project.id} {project.name} mode={mode}: '
                f'{dirty}/{total} lesson row(s) reset '
                f'({retired} retired by decay, status left alone)'
            )

        summary = (
            f'{projects_touched} project(s), {rows_reset} lesson row(s) reset, '
            f'{rows_retired} retired-by-decay row(s) left as-is '
            f'({skipped} project(s) skipped, mode=on)'
        )
        if dry_run:
            self.stdout.write(f'dry-run complete: {summary}')
        else:
            self.stdout.write(self.style.SUCCESS(f'reset complete: {summary}'))
