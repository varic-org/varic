"""devtools 0214 leaves every extension build readable as the agent's run.

A build still in flight on a ticket ends failed with the reason and its pending marks read
`no_outcome`; a mark recorded as applied reads `placed`; one recorded as skipped or asked
reads `could_not_place` with its note as the reason; and a build the agent is running is
untouched.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_0214_extension_builds_on_the_agent_only
    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_0214_extension_builds_on_the_agent_only
"""

from django.contrib.auth.models import User
from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase, tag

from devtools.factories import mkproject_at

BEFORE = [('devtools', '0213_extension_build_on_agent')]
AFTER = [('devtools', '0214_extension_builds_on_the_agent_only')]
ENDED = 'This build was still running when Varic was updated. Press Build again.'


@tag('desktop')
class ExtensionBuildsOnTheAgentOnly(TransactionTestCase):
    def migrate(self, target):
        executor = MigrationExecutor(connection)
        executor.loader.build_graph()
        executor.migrate(target)
        return executor.loader.project_state(target).apps

    def tearDown(self):
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())

    def test_old_builds_and_their_marks_read_in_todays_states(self):
        apps = self.migrate(BEFORE)
        Build = apps.get_model('devtools', 'ExtensionBuild')
        Verdict = apps.get_model('devtools', 'ExtensionVerdict')
        Session = apps.get_model('devtools', 'RunSession')
        user = User.objects.create_user('own', 'own@t.com', 'pw')
        project = mkproject_at(BEFORE[0], name='One', owner=user)
        own = {'project_id': project.pk, 'created_by_id': user.pk, 'origin': 'https://a.test'}

        def build(n, **kw):
            return Build.objects.create(
                **own, build_id=f'bld_{n}', idempotency_key=f'bld_{n}', packet={}, **kw
            )

        def mark(of, entry, decision, **kw):
            return Verdict.objects.create(
                build=of, entry_id=entry, decision=decision, evidence_class='C', **kw
            )

        stream = Session.objects.create(owner_id=user.pk, project_id=project.pk, name='s')
        on_ticket = build(1, status='running', stream=stream)
        pending = mark(on_ticket, 'e_1', 'pending')
        on_agent = build(2, status='running')
        kept = mark(on_agent, 'e_1', 'pending')
        old = build(3, status='done', stream=stream)
        applied = mark(old, 'e_1', 'applied_flagged')
        skipped = mark(old, 'e_2', 'skipped', note='The evidence was weak.')
        asked = mark(old, 'e_3', 'asked', note='Which one?', outcome_reason='answered: the left')

        apps = self.migrate(AFTER)
        Build = apps.get_model('devtools', 'ExtensionBuild')
        Verdict = apps.get_model('devtools', 'ExtensionVerdict')

        def state(row):
            got = Verdict.objects.get(pk=row.pk)
            return got.decision, got.outcome_reason

        failed = Build.objects.get(pk=on_ticket.pk)
        self.assertEqual((failed.status, failed.failure_reason), ('failed', ENDED))
        self.assertEqual(state(pending), ('no_outcome', 'the build did not finish'))
        self.assertEqual(Build.objects.get(pk=on_agent.pk).status, 'running')
        self.assertEqual(state(kept), ('pending', ''))
        self.assertEqual(Build.objects.get(pk=old.pk).status, 'done')
        self.assertEqual(state(applied), ('placed', ''))
        self.assertEqual(state(skipped), ('could_not_place', 'The evidence was weak.'))
        self.assertEqual(state(asked), ('could_not_place', 'answered: the left'))
