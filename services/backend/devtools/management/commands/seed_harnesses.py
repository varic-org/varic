"""Re-apply the built-in harnesses. Idempotent, and safe on a populated database.

    python manage.py seed_harnesses            # apply, report what changed
    python manage.py seed_harnesses --check    # report only, exit 1 if anything is off

THE GAP THIS CLOSES. The built-ins were only ever written by data migrations, and a data
migration runs once per database forever. Delete the rows and `migrate` will not bring them
back — it believes it already did. On 2026-09-25 uat lost the whole table: every cloud project
served an empty harness library, no project could claim work, and there was no supported way
back. `create_harness` forces `is_builtin=False`, `update_harness` refuses a builtin, and
rolling back to 0072 would have reversed fourteen schema migrations. It was repaired with
hand-written SQL.

WHY IT DOES NOT TOUCH A CUSTOM ROW. Customs are user data keyed on the same table. This command
writes exactly the ids in `devtools.harness.builtins`, and the only thing it will ever change
about a row it did not create is `is_builtin` — see below.

WHY IT CAN FLIP `is_builtin` BACK ON. A row carrying one of our ids with `is_builtin=False` is
either corruption or a user who found a way to make one; either way `_harness_out` would offer
it as editable and `update_harness` would let them rewrite what every project inherits. The
id namespace is ours, so the flag follows the id.

`created_at` IS STAMPED FROM THE TABLE'S ORDER, not from `now()`. `DevToolsHarness.Meta.ordering`
is `created_at` and the list endpoint sorts `-is_builtin, created_at`, so seeding onto an empty
database with wall-clock timestamps would reorder the picker by whatever order the loop happened
to run in. Existing rows keep the `created_at` they already have — reordering a live install's
picker is not this command's business.
"""

import datetime

from django.core.management.base import BaseCommand
from django.utils import timezone

from devtools.harness.builtins import BUILTIN_HARNESSES
from devtools.models import DevToolsHarness

#: The instant the first built-in is stamped with on a fresh seed. A fixed point in the past,
#: one second apart per row, so the order is this module's and never the loop's — and so two
#: databases seeded on different days sort identically.
_EPOCH = datetime.datetime(2026, 8, 5, 0, 0, 0, tzinfo=datetime.UTC)

#: Columns this command owns on a built-in row. `owner` is absent on purpose: a built-in is
#: owned by nobody and a stray owner would scope it to one account (`list_harnesses` filters
#: `Q(is_builtin=True) | Q(owner=request.user)`), hiding it from everyone else.
_FIELDS = (
    'name',
    'description',
    'worker_model',
    'review_model',
    'worker_effort',
    'review_effort',
    'premap_enabled',
    'arch_review_enabled',
    'agent_models',
)


def _differences(row, spec):
    """Which owned columns disagree with the spec, as {column: (stored, wanted)}."""
    out = {}
    for field in _FIELDS:
        stored, wanted = getattr(row, field), spec[field]
        # `description` is NOT NULL with blank=True, and `agent_models` defaults to {} — a
        # historical row may hold '' or {} where the spec holds the same thing typed
        # differently, and reporting that as a difference would make --check permanently red.
        if (stored or None) != (wanted or None):
            out[field] = (stored, wanted)
    if not row.is_builtin:
        out['is_builtin'] = (False, True)
    return out


class Command(BaseCommand):
    help = 'Create or repair the built-in harnesses (idempotent).'

    def add_arguments(self, parser):
        parser.add_argument(
            '--check',
            action='store_true',
            help='Report what would change and exit 1 if anything would; write nothing.',
        )

    def handle(self, *args, **options):
        check = options['check']
        created, repaired, ok = [], [], []

        for index, spec in enumerate(BUILTIN_HARNESSES):
            row = DevToolsHarness.objects.filter(id=spec['id']).first()
            if row is None:
                created.append(spec['id'])
                if not check:
                    DevToolsHarness.objects.create(
                        id=spec['id'],
                        is_builtin=True,
                        owner=None,
                        created_at=_EPOCH + datetime.timedelta(seconds=index),
                        updated_at=timezone.now(),
                        **{f: spec[f] for f in _FIELDS},
                    )
                continue

            diff = _differences(row, spec)
            if not diff:
                ok.append(spec['id'])
                continue

            repaired.append((spec['id'], diff))
            if not check:
                for field in _FIELDS:
                    setattr(row, field, spec[field])
                row.is_builtin = True
                row.owner = None
                # created_at is deliberately NOT touched: this row already has a place in
                # the picker's order and a live install should not see it move.
                row.save(update_fields=[*_FIELDS, 'is_builtin', 'owner', 'updated_at'])

        verb = 'would create' if check else 'created'
        for hid in created:
            self.stdout.write(self.style.SUCCESS(f'  {verb} {hid}'))
        verb = 'would repair' if check else 'repaired'
        for hid, diff in repaired:
            columns = ', '.join(
                f'{k}: {stored!r} -> {wanted!r}' for k, (stored, wanted) in diff.items()
            )
            self.stdout.write(self.style.WARNING(f'  {verb} {hid} ({columns})'))

        customs = DevToolsHarness.objects.filter(is_builtin=False).count()
        self.stdout.write(
            f'{len(BUILTIN_HARNESSES)} built-ins: {len(ok)} already correct, '
            f'{len(created)} missing, {len(repaired)} wrong. '
            f'{customs} custom harness(es) left untouched.'
        )

        if check and (created or repaired):
            # A non-zero exit so a gate or a deploy step can ask the question without
            # parsing prose.
            raise SystemExit(1)
