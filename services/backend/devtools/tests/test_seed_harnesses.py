"""`manage.py seed_harnesses` — the way back from a lost built-in table.

THE INCIDENT THIS ANSWERS. uat lost every row of `devtools_devtoolsharness` on 2026-09-25.
Every cloud project served an empty harness library and none could claim work. `migrate` was
no help: the data migrations that seeded those rows (0075, 0083, 0086) were already recorded
as applied and a data migration runs once per database forever. `create_harness` forces
`is_builtin=False`; `update_harness` refuses a built-in; reversing to 0072 would have taken
fourteen schema migrations with it. The table was repaired with hand-written SQL.

So the rule under test is not "the command writes some rows". It is: AFTER A TOTAL LOSS, THE
COMMAND RESTORES EXACTLY THE STATE THE MIGRATIONS PRODUCE — ids, every owned column, and the
picker's order — and it does so without touching anything a user owns.

Run: python3 -m pytest devtools/tests/test_seed_harnesses.py
  or infra/scripts/backend_tests.sh devtools.tests.test_seed_harnesses
"""

from io import StringIO

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from devtools.harness.builtins import BUILTIN_HARNESSES
from devtools.models import DevToolsHarness

#: What the command owns on a row. Mirrors the command's own `_FIELDS`; spelled out here
#: rather than imported so a column quietly dropped from the command's list fails this test
#: instead of disappearing from both sides at once.
OWNED = (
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


def snapshot():
    """Every built-in as plain data, in the order the list endpoint serves them."""
    return [
        {f: getattr(h, f) for f in (*OWNED, 'id', 'is_builtin')}
        for h in DevToolsHarness.objects.filter(is_builtin=True).order_by('created_at')
    ]


def run(*args):
    out = StringIO()
    call_command('seed_harnesses', *args, stdout=out, stderr=out)
    return out.getvalue()


class SeedHarnessesTest(TestCase):
    def test_the_migrated_database_already_satisfies_the_command(self):
        """The table and the migrations must agree. If they ever drift, every other
        assertion here is comparing the command against itself."""
        output = run('--check')
        self.assertIn('0 missing, 0 wrong', output)

    def test_a_total_loss_is_restored_exactly(self):
        before = snapshot()
        self.assertEqual(len(before), len(BUILTIN_HARNESSES))

        DevToolsHarness.objects.all().delete()
        self.assertEqual(DevToolsHarness.objects.count(), 0)

        run()

        # Same rows, same columns, SAME ORDER — the ordering matters on its own: the list
        # endpoint sorts on created_at, so a restore that stamped now() would reshuffle the
        # picker under every user while every individual row looked correct.
        self.assertEqual(snapshot(), before)

    def test_check_reports_a_loss_without_repairing_it(self):
        DevToolsHarness.objects.all().delete()
        with self.assertRaises(SystemExit) as raised:
            run('--check')
        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(DevToolsHarness.objects.count(), 0)

    def test_a_rewritten_builtin_is_put_back(self):
        row = DevToolsHarness.objects.get(id='claude')
        row.worker_model = 'something-else'
        row.review_effort = 'low'
        row.agent_models = {'architect': 'wrong-model'}
        row.save()

        output = run()
        self.assertIn('repaired claude', output)

        row.refresh_from_db()
        spec = next(h for h in BUILTIN_HARNESSES if h['id'] == 'claude')
        for field in OWNED:
            self.assertEqual(getattr(row, field), spec[field], field)

    def test_a_builtin_demoted_to_editable_is_promoted_back(self):
        """`is_builtin=False` on one of our ids makes `update_harness` accept edits to a row
        every project inherits. The id namespace is ours, so the flag follows the id."""
        DevToolsHarness.objects.filter(id='quick_fix').update(is_builtin=False)
        run()
        self.assertTrue(DevToolsHarness.objects.get(id='quick_fix').is_builtin)

    def test_a_custom_harness_is_never_touched(self):
        user = User.objects.create_user('someone', password='x')
        mine = DevToolsHarness.objects.create(
            id='deadbeef' * 4,
            name='Mine',
            owner=user,
            is_builtin=False,
            worker_model='claude-sonnet-4-6',
            review_model='claude-sonnet-4-6',
        )
        DevToolsHarness.objects.all().filter(is_builtin=True).delete()

        output = run()

        mine.refresh_from_db()
        self.assertEqual(mine.name, 'Mine')
        self.assertEqual(mine.owner, user)
        self.assertFalse(mine.is_builtin)
        self.assertIn('1 custom harness(es) left untouched', output)

    def test_a_builtin_never_acquires_an_owner(self):
        """`list_harnesses` filters `Q(is_builtin=True) | Q(owner=request.user)`. An owner on
        a built-in does not hide it — but it scopes every other read that joins on owner, so
        the command must leave it null on create AND clear it on repair."""
        user = User.objects.create_user('someone', password='x')
        DevToolsHarness.objects.filter(id='codex').update(owner=user, name='Tampered')
        run()
        self.assertIsNone(DevToolsHarness.objects.get(id='codex').owner)

    def test_running_it_twice_changes_nothing_the_second_time(self):
        DevToolsHarness.objects.all().delete()
        run()
        after_first = snapshot()

        output = run()

        self.assertEqual(snapshot(), after_first)
        self.assertIn(f'{len(BUILTIN_HARNESSES)} already correct', output)

    def test_quick_fix_survives_although_no_human_picks_it(self):
        """It is not in LISTED_BUILTIN_IDS, so it is invisible in the picker — and the
        comment-fix workflow stamps it per ticket, so a restore that only wrote the six
        LISTED built-ins would leave that workflow pointing at a missing row."""
        DevToolsHarness.objects.all().delete()
        run()
        self.assertTrue(DevToolsHarness.objects.filter(id='quick_fix', is_builtin=True).exists())
