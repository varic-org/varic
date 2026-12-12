"""The one switch, and the cloud adapter over the resolver both planes share.

Three claims are load-bearing here and none is obvious from the code:

  1. **Absent reads OFF; every shipped seed says ON.** An absent key is off, so a node
     written by hand before the switch existed is unchanged — and every `type: 'agent'`
     node in every shipped seed, on both planes, carries `'true'` (OWNED_MCP_CLIENT_PLAN
     D3). Walked from the seed registries, never named by hand, so a
     seed added later cannot ship off by omission.
  2. **A source that is not used is NAMED, with a reason.** Nobody ticks a tool on this
     step, so the run's report is the only way a human learns which sources a diagnosis
     rests on. A source dropped in silence is indistinguishable from one that answered and
     had nothing to say.
  3. **The header map is forwarded WHOLE** (R329 v1). The connector took one Bearer token;
     the owned client sends whatever the row stored, `Sentry-Bearer` and a second header
     included. The connector and its one-token limit are gone (PR-5); the owned client is
     the only path on every cloud loop (`test_no_vendor_mcp_client.py`).

The brief and `with_facts` moved to `llm_core/sources/facts.py` and are tested there.

Run:
    bash infra/scripts/backend_tests.sh agentbuilder.tests.test_agent_sources
"""

import json

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase

from credentials_core.sources import SOURCES_SELECTED
from devtools.factories import public_dns

from .. import default_workflows, tool_catalog
from ..agent_sources import USE_PROJECT_SOURCES, project_sources, wants_sources
from ..default_workflows import DEFAULT_WORKFLOWS, DEPRECATED_WORKFLOWS
from ..fixtures import project_for
from ..models import Connection

_dns = public_dns()
setUpModule, tearDownModule = _dns.start, _dns.stop


class TheSwitchIsOffUnlessAskedTests(SimpleTestCase):
    def test_an_absent_key_is_off(self):
        self.assertFalse(wants_sources({}))
        self.assertFalse(wants_sources(None))

    def test_the_string_forms_a_form_post_produces_are_on(self):
        """The canvas round-trips cfg values as strings. A switch that only works when the
        value happens to be a real bool is a switch that silently does nothing."""
        for raw in (True, 'true', 'True', '1', 'yes'):
            self.assertTrue(wants_sources({USE_PROJECT_SOURCES: raw}), raw)
        for raw in (False, 'false', '0', '', None, 'off'):
            self.assertFalse(wants_sources({USE_PROJECT_SOURCES: raw}), raw)


class TheSwitchIsOnForEverySeededAgentStepTests(SimpleTestCase):
    """R325 v2 (D3): on by default for EVERY agent step in every shipped seed."""

    def _steps(self):
        for tpl in DEFAULT_WORKFLOWS + DEPRECATED_WORKFLOWS:
            for n in tpl['nodes']:
                yield f'{tpl["seed_key"]}/{n["id"]}', n

    def test_every_seeded_agent_step_ships_with_sources_on(self):
        agents = [(w, n) for w, n in self._steps() if n['type'] == 'agent']
        # three Slack lanes, Investigate, and the seven-step review panel — a walk that
        # found fewer would be reading the wrong registry, not proving anything
        self.assertGreaterEqual(len(agents), 11, [w for w, _n in agents])
        for where, n in agents:
            self.assertEqual(
                n['config']['cfg'].get(USE_PROJECT_SOURCES),
                'true',
                f'{where} ships without the project sources — every seeded agent step is on',
            )

    def test_no_seeded_agent_step_restricts_itself_to_named_sources(self):
        """Every source is the shipped default: a seed that named connection ids would ship ids
        that exist in no customer's project. The key is a human's, written on the node
        from the picker, never emitted by a seed — which is also what keeps the upgrade
        machinery and the legacy pin lists untouched."""
        for where, n in self._steps():
            self.assertNotIn(SOURCES_SELECTED, n['config'].get('cfg') or {}, where)

    def test_the_selection_key_is_spelled_the_way_the_form_writes_it(self):
        """The form writes `sources_selected` on both planes; the one reader lives in
        `credentials_core.sources`, which both adapters import — one spelling, no twin."""
        self.assertEqual(SOURCES_SELECTED, 'sources_selected')

    def test_no_other_step_carries_the_key(self):
        """`classify` is an `llm` node, not an agent step; a trigger, a gate and an action
        have no model to hand a tool to. The key on any of them is a seed lying about what
        that step can reach."""
        for where, n in self._steps():
            if n['type'] == 'agent':
                continue
            self.assertNotIn(USE_PROJECT_SOURCES, n['config'].get('cfg') or {}, where)

    def test_the_upgrade_spells_the_key_the_reader_reads(self):
        """`default_workflows` carries its own literal so the list endpoint does not import
        this package's resolver; one spelling drifting is an upgrade that flips nothing."""
        self.assertEqual(default_workflows._USE_PROJECT_SOURCES, USE_PROJECT_SOURCES)


class ItIsNotACatalogRowTests(SimpleTestCase):
    """The byte-pin does not apply, and this is the evidence rather than the assertion.

    `tool_catalog.py` governs the capabilities varic DECLARES; two implementations of one
    declared name is the failure it exists to stop. A third party's tools are declared at
    run time by that third party. So the switch is a node config key, the catalog is not
    touched, and nothing in this release adds a row to it."""

    def test_the_catalog_has_no_row_for_this_and_no_tool_named_after_a_source(self):
        ids = {t['id'] for t in tool_catalog.TOOLS}
        self.assertNotIn(USE_PROJECT_SOURCES, ids)
        for tid in ids:
            self.assertNotIn('mcp', tid.lower(), f'{tid} names a protocol, not a capability')

    def test_the_switch_is_not_read_through_the_catalog(self):
        """A source is never `known()` — that function is the catalog's membership test, and
        putting the switch through it would make the pinned file the gate again."""
        self.assertEqual(tool_catalog.known([USE_PROJECT_SOURCES]), [])


class WhatCountsAsASourceTests(TestCase):
    """The shared resolver over REAL rows: the adapter can only be wrong about where the
    rows come from, so what is pinned here is that a Django `Connection` reaches it in the
    shape it reads — id, name, integration, public_config, enabled, the decrypted secret."""

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def _conn(self, **kw):
        kw.setdefault('integration', 'http')
        kw.setdefault('name', 'logs')
        kw.setdefault('public_config', {'transport': 'http', 'url': 'https://logs.example/mcp'})
        return Connection.objects.create(project=self.project, owner=self.user, **kw)

    def test_a_selection_by_id_reaches_the_resolver_over_this_planes_rows(self):
        """The ids the picker stores are this plane's `Connection.id`s; the adapter hands
        them through and the shared resolver does the rest."""
        keep = self._conn(name='sentry')
        self._conn(name='logs', enabled=False)
        sources, not_reached = project_sources(self.project, selected={str(keep.id)})
        self.assertEqual([s['name'] for s in sources], ['sentry'])
        self.assertEqual(not_reached, [])

    def test_a_connection_with_an_address_is_a_source(self):
        self._conn()
        sources, not_reached = project_sources(self.project)
        self.assertEqual([s['name'] for s in sources], ['logs'])
        self.assertEqual(sources[0]['url'], 'https://logs.example/mcp')
        self.assertEqual(sources[0]['auth'], {'mode': 'headers', 'headers': {}})
        self.assertEqual(not_reached, [])

    def test_a_connection_with_no_address_is_not_a_source_and_not_a_failure(self):
        """The Slack workspace varic posts to and the GitHub account it opens PRs with are
        connections for a different job. Listing them as unreachable sources would put two
        permanent apologies on every diagnosis."""
        self._conn(integration='slack', name='acme workspace', public_config={'team_id': 'T1'})
        self._conn(integration='github', name='GitHub', public_config={})
        self.assertEqual(project_sources(self.project), ([], []))

    def test_a_turned_off_source_is_named_with_its_reason(self):
        self._conn(enabled=False)
        sources, not_reached = project_sources(self.project)
        self.assertEqual(sources, [])
        self.assertEqual(not_reached, [{'name': 'logs', 'reason': 'turned off in Integrations'}])

    def test_a_source_outside_USABLE_is_named_with_its_state(self):
        """`expired` is deliberately outside `USABLE`: a grant the vendor has already ended
        must refuse before the run, with a sentence naming the connection."""
        self._conn(
            public_config={
                'transport': 'http',
                'url': 'https://logs.example/mcp',
                'grant_expired': True,
            }
        )
        sources, not_reached = project_sources(self.project)
        self.assertEqual(sources, [])
        self.assertEqual(not_reached[0]['name'], 'logs')
        self.assertIn('expired', not_reached[0]['reason'])

    def test_a_transport_the_client_cannot_speak_is_named_rather_than_dropped(self):
        """stdio stays out of scope, stated rather than discovered."""
        self._conn(name='mongo', public_config={'transport': 'stdio', 'url': 'mongodb-mcp'})
        sources, not_reached = project_sources(self.project)
        self.assertEqual(sources, [])
        self.assertIn('stdio', not_reached[0]['reason'])

    def test_the_order_is_stable(self):
        """An unstable order is a step that reaches a different set of sources between two
        runs of the same graph."""
        for name in ('c', 'a', 'b'):
            self._conn(name=name)
        first = [s['name'] for s in project_sources(self.project)[0]]
        self.assertEqual(first, [s['name'] for s in project_sources(self.project)[0]])
        self.assertEqual(first, ['c', 'a', 'b'])  # creation order, not alphabetical


class TheHeaderMapIsForwardedWholeTests(TestCase):
    """R329 v1, on rows the running app writes.

    The map is a JSON STRING inside the secret blob, which is itself encrypted JSON —
    two decodes to read one header back, and the resolver does both. Whatever it holds
    reaches the source's `auth` verbatim: nothing here judges a scheme.
    """

    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='p')

    def _conn(self, headers, **kw):
        kw.setdefault('name', 'logs')
        c = Connection.objects.create(
            project=self.project,
            owner=self.user,
            integration='http',
            public_config={'transport': 'http', 'url': 'https://logs.example/mcp'},
            **kw,
        )
        if headers is not None:
            c.secret_config = {'headers': json.dumps(headers)}
            c.save(update_fields=['secret_config_enc'])
        return c

    def _auth(self):
        sources, not_reached = project_sources(self.project)
        self.assertEqual(not_reached, [])
        return sources[0]['auth']

    def test_a_sentry_bearer_line_and_a_second_header_reach_the_source_verbatim(self):
        """The row the connector could not dial. Under the owned client it simply works."""
        self._conn({'Authorization': 'Sentry-Bearer sk-live', 'X-Tenant': 'acme'})
        self.assertEqual(
            self._auth(),
            {
                'mode': 'headers',
                'headers': {'Authorization': 'Sentry-Bearer sk-live', 'X-Tenant': 'acme'},
            },
        )

    def test_a_plain_bearer_line_is_forwarded_as_the_line_not_as_a_token(self):
        self._conn({'Authorization': 'Bearer sk-live'})
        self.assertEqual(self._auth()['headers'], {'Authorization': 'Bearer sk-live'})

    def test_a_row_with_no_headers_is_an_open_server_with_an_empty_map(self):
        self._conn(None)
        self.assertEqual(self._auth()['headers'], {})

    def test_an_undecodable_secret_is_no_headers_not_a_crash(self):
        c = self._conn(None)
        c.secret_config = {'headers': 'not json at all'}
        c.save(update_fields=['secret_config_enc'])
        self.assertEqual(self._auth()['headers'], {})
