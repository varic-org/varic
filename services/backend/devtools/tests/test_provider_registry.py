"""The ONE provider registry (`devtools/providers.py`): which AI providers the app offers, how
each one connects, and in which scope. A personal plan (Claude subscription, ChatGPT sign-in) is
"Just me, on this computer" or a local project's -- never the team's, never a cloud project's.
A `hidden` provider keeps its plumbing and is drawn on no screen; none is hidden today.

infra/scripts/backend_tests.sh devtools.tests.test_provider_registry
"""

from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.test import TestCase, override_settings, tag

from .. import agents_login, llm_tokens, providers, readiness_local, setup_models, workspace_keys
from ..factories import attach_box, mkproject, workspace_for

DESKTOP = {'PERSONAL_LOGINS_STORE': True, 'MODEL_ACCESS_SUBSCRIPTION_STORE': True}
HOSTED = {'PERSONAL_LOGINS_STORE': False, 'MODEL_ACCESS_SUBSCRIPTION_STORE': False}
SHOWN = ['anthropic', 'openai', 'google', 'openrouter', 'endpoint']
HIDDEN = mock.patch.dict(providers.BY_ID['openrouter'], {'hidden': True})


def _methods(view):
    return {p['id']: p['methods'] for p in view['providers']}


class RegistryTest(TestCase):
    def test_every_provider_once_and_every_one_shown(self):
        ids = [p['id'] for p in providers.REGISTRY]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, SHOWN)
        self.assertEqual([p['id'] for p in providers.visible()], SHOWN)

    def test_a_hidden_provider_is_on_no_screen_and_keeps_its_plumbing(self):
        with HIDDEN:
            shown = [p['id'] for p in providers.visible()]
            self.assertEqual(shown, [p for p in SHOWN if p != 'openrouter'])
            self.assertEqual([p['id'] for p in providers.view()['providers']], shown)
            self.assertIn('openrouter', providers.keyed())

    def test_automatic_tries_a_gateway_after_every_vendors_own_decisions(self):
        gateway = [
            bool(providers.BY_ID[o['provider']]['live_models']) for o in providers.deciders()
        ]
        self.assertEqual(gateway, sorted(gateway))
        self.assertEqual(providers.deciders()[-1]['provider'], 'openrouter')
        for p in providers.REGISTRY:
            if p['decides']:
                self.assertEqual(
                    p['decides']['rank'] >= providers.LAST, bool(p['live_models']), p['id']
                )

    def test_a_personal_plan_is_never_a_team_method(self):
        for p in providers.REGISTRY:
            for m in p['methods']:
                self.assertEqual(m['personal'], m['kind'] in providers.PERSONAL, (p['id'], m))


@tag('desktop')
class ScopeTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('o', 'o@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.client.force_login(self.user)

    def _get(self, **query):
        return self.client.get('/api/devtools/providers/', query)

    @override_settings(**HOSTED)
    def test_the_team_connects_keys_and_servers_only(self):
        view = self._get(workspace_id=self.ws.id).json()
        self.assertEqual(view['scope'], 'team')
        self.assertEqual(
            _methods(view),
            {'anthropic': ['api_key'], 'openai': ['api_key'], 'google': ['api_key'],
             'openrouter': ['api_key'], 'endpoint': ['server']},
        )  # fmt: skip

    @override_settings(**DESKTOP)
    def test_just_me_on_this_computer_adds_the_personal_plans(self):
        view = self._get(workspace_id=self.ws.id).json()
        self.assertEqual(view['scope'], 'just_me')
        self.assertEqual(_methods(view)['anthropic'], ['api_key', 'subscription'])
        self.assertEqual(_methods(view)['openai'], ['api_key', 'chatgpt'])
        self.assertEqual([p['id'] for p in view['providers']], SHOWN)

    @override_settings(**DESKTOP)
    def test_a_local_project_may_hold_a_plan_a_cloud_one_may_not(self):
        local = mkproject(name='L', owner=self.user, execution_mode='local')
        attach_box(local, this_computer=True)
        cloud = mkproject(name='C', owner=self.user, execution_mode='cloud')
        self.assertEqual(
            _methods(self._get(project_id=local.id).json())['openai'], ['api_key', 'chatgpt']
        )
        self.assertEqual(_methods(self._get(project_id=cloud.id).json())['openai'], ['api_key'])
        self.assertEqual(_methods(self._get(project_id=cloud.id).json())['anthropic'], ['api_key'])

    @override_settings(**HOSTED)
    def test_hosted_never_offers_a_plan_even_for_a_would_be_local_project(self):
        self.assertEqual(_methods(self._get(local='true').json())['anthropic'], ['api_key'])

    @override_settings(**DESKTOP)
    def test_a_would_be_project_follows_where_it_runs(self):
        self.assertEqual(
            _methods(self._get(local='true').json())['anthropic'], ['api_key', 'subscription']
        )
        self.assertEqual(_methods(self._get(local='false').json())['anthropic'], ['api_key'])

    @override_settings(**HOSTED)
    def test_connected_reads_what_acts_in_the_scope(self):
        with mock.patch.object(workspace_keys.agent_models, 'fetch', return_value=[]):
            workspace_keys.save(self.user, self.ws, 'google', 'AIza-a-key-long-enough')
        connected = {
            p['id']: p['connected'] for p in self._get(workspace_id=self.ws.id).json()['providers']
        }
        self.assertEqual(
            connected,
            {'anthropic': False, 'openai': False, 'google': True, 'openrouter': False,
             'endpoint': False},
        )  # fmt: skip

    def test_another_workspace_is_refused(self):
        other = workspace_for(User.objects.create_user('x', 'x@t.com', 'pw'))
        self.assertEqual(self._get(workspace_id=other.id).status_code, 403)

    def test_without_a_scope_it_is_the_registry(self):
        view = self._get().json()
        self.assertEqual([p['id'] for p in view['providers']], SHOWN)
        self.assertNotIn('connected', view['providers'][0])


class DerivedListsTest(TestCase):
    """Every backend provider list is the registry's, with no change in what it says."""

    def test_the_lists(self):
        self.assertEqual(workspace_keys.KEYED, ('anthropic', 'openai', 'google', 'openrouter'))
        self.assertEqual(
            set(llm_tokens.PROXIED), {'anthropic', 'openai', 'google', 'openrouter', 'endpoint'}
        )
        self.assertEqual(llm_tokens.base_urls(['google', 'openrouter']), {
            'google': f'{settings.PUBLIC_APP_URL}/llm/google/v1beta',
            'openrouter': f'{settings.PUBLIC_APP_URL}/llm/openrouter/v1',
        })  # fmt: skip
        self.assertEqual(workspace_keys.LABELS['subscription'], 'Claude subscription')
        self.assertEqual(workspace_keys.LABELS['google'], 'Gemini')
        self.assertEqual(agents_login.LABELS['endpoint'], 'My model')
        self.assertEqual(setup_models.VENDOR['google'], 'Google Gemini')
        self.assertEqual(setup_models.VENDOR['anthropic'], 'Claude')
        self.assertEqual(readiness_local._VENDOR['openai'], 'OpenAI')

    def test_an_agent_is_never_offered_a_hidden_provider_but_one_on_it_still_runs(self):
        ctx = mock.Mock()
        with (
            mock.patch.object(
                agents_login, 'resolved_keys', return_value={'openrouter': ('k', 'workspace')}
            ),
            mock.patch.object(agents_login, '_subscription', return_value=''),
            mock.patch.object(agents_login, '_chatgpt', return_value=''),
            mock.patch.object(agents_login, '_server', return_value={}),
            mock.patch.object(agents_login, '_default', return_value=''),
        ):
            self.assertEqual([p['id'] for p in agents_login.offered(ctx)], ['openrouter'])
            with HIDDEN:
                self.assertEqual(agents_login.offered(ctx), [])
                self.assertEqual([p['id'] for p in agents_login.available(ctx)], ['openrouter'])


class OneListTest(TestCase):
    """A provider list written anywhere but the registry is the drift this rule exists to stop:
    a literal list, tuple, set or dict naming two or more providers outside `providers.py`.
    Comparisons (`provider in ('anthropic', 'endpoint')`) are behaviour, not a list."""

    def test_no_provider_list_outside_the_registry(self):
        import ast
        from pathlib import Path

        root = Path(providers.__file__).parent
        names = set(providers.ids())
        found = []
        for path in root.rglob('*.py'):
            rel = path.relative_to(root)
            # A `*_harness.py` is test support (fixture keys per vendor), not a product list.
            skip = rel.as_posix() in ('providers.py', 'model_catalog_gen.py')
            skip = skip or rel.name.endswith('_harness.py')
            if skip or {'tests', 'migrations'} & set(rel.parts):
                continue
            tree = ast.parse(path.read_text())
            compared = {
                id(c) for n in ast.walk(tree) if isinstance(n, ast.Compare) for c in n.comparators
            }
            for node in ast.walk(tree):
                if id(node) in compared:
                    continue
                if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
                    items = node.elts
                elif isinstance(node, ast.Dict):
                    items = [*node.keys, *node.values]
                else:
                    continue
                hits = {i.value for i in items if isinstance(i, ast.Constant) and i.value in names}
                if len(hits) >= 2:
                    found.append(f'{rel}:{node.lineno} {sorted(hits)}')
        self.assertEqual(found, [], 'derive these from devtools/providers.py')
