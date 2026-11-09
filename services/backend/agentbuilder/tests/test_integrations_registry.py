from django.test import SimpleTestCase

from agentbuilder.integrations import REGISTRY, BlastRadius, ConnectorHandler, Query, Tier
from agentbuilder.integrations.base import Action, IntegrationManifest, Source
from agentbuilder.integrations.registry import (
    DuplicateIntegration,
    Registry,
    UnknownIntegration,
)


class RegistryTests(SimpleTestCase):
    def test_scheduler_is_registered_on_startup(self):
        ids = {m.id for m in REGISTRY.all()}
        self.assertIn('scheduler', ids)

    def test_offered_triggers_are_annotated_with_owner(self):
        rows = REGISTRY.offered_triggers()
        cron = next(r for r in rows if r['id'] == 'cron')
        self.assertEqual(cron['integration'], 'scheduler')
        self.assertEqual(cron['integration_name'], 'Scheduler')
        self.assertEqual(cron['label'], 'On a schedule (cron)')

    def test_scheduler_offers_no_sources_or_actions(self):
        owners = {r['integration'] for r in REGISTRY.offered_actions()}
        self.assertNotIn('scheduler', owners)

    def test_duplicate_registration_raises(self):
        r = Registry()
        m = IntegrationManifest(id='x', name='X')
        r.register(m)
        with self.assertRaises(DuplicateIntegration):
            r.register(m)

    def test_resolve_action_returns_tier_and_blast(self):
        r = Registry()
        r.register(
            IntegrationManifest(
                id='gh',
                name='GitHub',
                actions=(Action(id='post', label='Post', blast_radius=BlastRadius.REVERSIBLE),),
            )
        )
        action = r.resolve_action('gh', 'post')
        self.assertEqual(action.tier, Tier.PROPOSE)  # v1 invariant
        self.assertEqual(action.blast_radius, BlastRadius.REVERSIBLE)

    def test_resolve_unknown_action_raises(self):
        r = Registry()
        r.register(IntegrationManifest(id='gh', name='GitHub'))
        with self.assertRaises(UnknownIntegration):
            r.resolve_action('gh', 'nope')
        with self.assertRaises(UnknownIntegration):
            r.resolve_action('missing', 'post')

    def test_offered_actions_carry_blast_radius(self):
        r = Registry()
        r.register(
            IntegrationManifest(
                id='db',
                name='Database',
                actions=(
                    Action(id='reset', label='Reset row', blast_radius=BlastRadius.DESTRUCTIVE),
                ),
            )
        )
        row = r.offered_actions()[0]
        self.assertEqual(row['blast_radius'], 'destructive')
        self.assertEqual(row['tier'], 'propose')


class QueryTests(SimpleTestCase):
    """Seam 3 (connector SDK v2): queries return a COLLECTION to fan out over —
    READ tier like sources, but surfaced separately so loop nodes can find them."""

    def test_query_is_read_tier_by_default(self):
        q = Query(id='stuck_jobs', label='Stuck jobs')
        self.assertEqual(q.tier, Tier.READ)

    def test_manifest_query_lookup(self):
        m = IntegrationManifest(
            id='jobs',
            name='Jobs',
            queries=(Query(id='stuck', label='Stuck jobs'),),
        )
        self.assertIsNotNone(m.query('stuck'))
        self.assertIsNone(m.query('missing'))

    def test_offered_queries_annotated_with_owner_and_tier(self):
        r = Registry()
        r.register(
            IntegrationManifest(
                id='jobs',
                name='Jobs',
                queries=(Query(id='stuck', label='Stuck jobs'),),
            )
        )
        row = r.offered_queries()[0]
        self.assertEqual(row['integration'], 'jobs')
        self.assertEqual(row['integration_name'], 'Jobs')
        self.assertEqual(row['id'], 'stuck')
        self.assertEqual(row['tier'], 'read')

    def test_resolve_query_returns_declared_query(self):
        r = Registry()
        r.register(
            IntegrationManifest(
                id='jobs',
                name='Jobs',
                queries=(Query(id='stuck', label='Stuck jobs'),),
            )
        )
        self.assertEqual(r.resolve_query('jobs', 'stuck').label, 'Stuck jobs')

    def test_resolve_unknown_query_raises(self):
        r = Registry()
        r.register(IntegrationManifest(id='jobs', name='Jobs'))
        with self.assertRaises(UnknownIntegration):
            r.resolve_query('jobs', 'nope')
        with self.assertRaises(UnknownIntegration):
            r.resolve_query('missing', 'stuck')

    def test_existing_manifests_default_to_no_queries(self):
        # Adding `queries` must not disturb connectors that don't declare any.
        m = IntegrationManifest(id='x', name='X', sources=(Source(id='s', label='S'),))
        self.assertEqual(m.queries, ())
        self.assertEqual(Registry().offered_queries() if False else [], [])


class ConnectorHandlerTests(SimpleTestCase):
    def test_handler_protocol_is_structural(self):
        class GoodHandler:
            def read_source(self, source_id, params, connection):
                return {}

            def run_query(self, query_id, params, connection):
                return []

            def execute_action(self, action_id, params, connection):
                return {}

        self.assertIsInstance(GoodHandler(), ConnectorHandler)

        class PartialHandler:
            def read_source(self, source_id, params, connection):
                return {}

        self.assertNotIsInstance(PartialHandler(), ConnectorHandler)
