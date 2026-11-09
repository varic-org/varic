"""Backfill RunJob.log_text into the external log store.

Run manually post-deploy (NOT a data migration — must not block the deploy).
Idempotent and batched: only touches rows with non-empty log_text and empty
log_uri. Pass --clear-text to blank log_text once it's safely externalized.
"""

from django.core.management.base import BaseCommand
from django.db.models import Q
from django.utils import timezone

from devtools.logstore import get_log_store
from devtools.models import RunJob


class Command(BaseCommand):
    help = 'Externalize existing RunJob.log_text into the configured log store.'

    def add_arguments(self, parser):
        parser.add_argument('--batch-size', type=int, default=200)
        parser.add_argument('--limit', type=int, default=0, help='Max rows to process (0 = all).')
        parser.add_argument(
            '--clear-text',
            action='store_true',
            help='Blank log_text after a successful store write.',
        )
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **opts):
        store = get_log_store()
        batch_size = opts['batch_size']
        limit = opts['limit']
        clear_text = opts['clear_text']
        dry_run = opts['dry_run']

        qs = (
            RunJob.objects.filter(log_uri='')
            .exclude(Q(log_text='') | Q(log_text__isnull=True))
            .order_by('id')
        )

        done = failed = 0
        last_id = 0
        while True:
            batch = list(qs.filter(id__gt=last_id)[:batch_size])
            if not batch:
                break
            for job in batch:
                last_id = job.id
                if limit and done >= limit:
                    self._report(done, failed)
                    return
                if dry_run:
                    done += 1
                    continue
                try:
                    uri = store.put(job, job.log_text)
                except Exception as e:  # noqa: BLE001 — report and continue
                    failed += 1
                    self.stderr.write(f'job {job.id}: store write failed: {e}')
                    continue
                fields = ['log_uri', 'log_size_bytes', 'log_stored_at']
                job.log_uri = uri
                job.log_size_bytes = len(job.log_text.encode('utf-8'))
                job.log_stored_at = timezone.now()
                if clear_text:
                    job.log_text = ''
                    fields.append('log_text')
                job.save(update_fields=fields)
                done += 1

        self._report(done, failed)

    def _report(self, done, failed):
        self.stdout.write(
            self.style.SUCCESS(f'backfill complete: {done} externalized, {failed} failed')
        )
