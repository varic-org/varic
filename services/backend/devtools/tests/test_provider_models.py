"""A live-catalog provider's models (`devtools/provider_models.py`): the listing the picker
suggests from, and "Used before" -- what a workspace ran work on, written after a run that
succeeded and never on a pick.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_provider_models
"""

import json
from datetime import timedelta
from unittest import mock

import httpx
from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import TestCase, override_settings, tag
from django.utils import timezone

from .. import provider_models, team_link
from ..factories import mkproject, workspace_for
from ..models import DevToolsTicket, Run, RunJob, RunnerToken, WorkspaceModelUse

LIVE = 'openrouter'
LISTED = 'openai'


def _raw(model, prompt='0.000003', completion='0.000015', **over):
    return {
        'id': model, 'name': model.title(), 'created': 1, 'context_length': 200000,
        'architecture': {'output_modalities': ['text']},
        'pricing': {'prompt': prompt, 'completion': completion},
        'supported_parameters': ['tools', 'max_tokens'], **over,
    }  # fmt: skip


def _serves(*rows, status=200):
    resp = httpx.Response(
        status, json={'data': list(rows)}, request=httpx.Request('GET', 'http://x')
    )
    return mock.patch.object(provider_models.httpx, 'get', return_value=resp)  # fmt: skip


def _down():
    return mock.patch.object(provider_models.httpx, 'get', side_effect=httpx.ConnectError('down'))


@tag('desktop')
class ListingTest(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        self.client.force_login(User.objects.create_user('m', 'm@t.com', 'pw'))
        self.url = f'/api/devtools/providers/{LIVE}/models/'

    def test_it_lists_what_the_picker_may_offer_priced_per_million(self):
        rows = [
            _raw('anthropic/claude-sonnet-4.5', created=5),
            _raw('meta-llama/llama-3.3-70b-instruct:free', '0', '0', created=9),
            _raw('acme/zero', '0', '0', created=4),
            _raw('acme/router', '-1', '-1', created=3),
            _raw('acme/no-tools', supported_parameters=['max_tokens']),
            _raw('acme/draws', architecture={'output_modalities': ['text', 'image']}),
            _raw('acme/' + 'x' * 90),
            _raw('acme/has space'),
            _raw('noslash'),
        ]
        with _serves(*rows) as get:
            body = self.client.get(self.url).json()
        self.assertEqual(get.call_args.args, ('https://openrouter.ai/api/v1/models',))
        self.assertFalse(get.call_args.kwargs['follow_redirects'])
        self.assertEqual(body['source'], 'live')
        self.assertTrue(body['fetched_at'])
        self.assertEqual(
            body['models'],
            [
                {'id': 'meta-llama/llama-3.3-70b-instruct:free', 'vendor': 'meta-llama',
                 'name': 'Meta-Llama/Llama-3.3-70B-Instruct:Free', 'context': 200000,
                 'price_in': 0.0, 'price_out': 0.0, 'free': True},
                {'id': 'anthropic/claude-sonnet-4.5', 'name': 'Anthropic/Claude-Sonnet-4.5',
                 'vendor': 'anthropic', 'context': 200000, 'price_in': 3.0, 'price_out': 15.0,
                 'free': False},
                {'id': 'acme/zero', 'name': 'Acme/Zero', 'vendor': 'acme', 'context': 200000,
                 'price_in': 0.0, 'price_out': 0.0, 'free': True},
                {'id': 'acme/router', 'name': 'Acme/Router', 'vendor': 'acme', 'context': 200000,
                 'price_in': None, 'price_out': None, 'free': False},
            ],
        )  # fmt: skip

    def test_the_longest_id_that_can_be_stored_is_kept(self):
        longest = 'a/' + 'x' * 87
        with _serves(_raw(longest), _raw(longest + 'x')):
            ids = [m['id'] for m in self.client.get(self.url).json()['models']]
        self.assertEqual(ids, [longest])

    def test_a_second_read_is_served_from_the_cache(self):
        with _serves(_raw('a/b')) as get:
            first = self.client.get(self.url).json()
            second = self.client.get(self.url).json()
        self.assertEqual(get.call_count, 1)
        self.assertEqual(second, {**first, 'source': 'cache'})

    def test_a_failed_refresh_serves_the_last_good_list(self):
        with _serves(_raw('a/b')):
            first = self.client.get(self.url).json()
        req = httpx.Request('GET', 'http://x')
        answers = (
            httpx.ConnectError('down'),
            httpx.ReadTimeout('slow'),
            [httpx.Response(503, request=req)],
            [httpx.Response(200, content=b'<html>', request=req)],
            [httpx.Response(200, json={'error': 'shape'}, request=req)],
            [httpx.Response(200, json={'data': [None]}, request=req)],
        )
        for answer in answers:
            cache.delete(f'providers:models:{LIVE}')  # the 15 minutes passed
            with mock.patch.object(provider_models.httpx, 'get', side_effect=answer):
                again = self.client.get(self.url)
            self.assertEqual(again.status_code, 200, answer)
            self.assertEqual(again.json(), {**first, 'source': 'cache'}, answer)

    def test_with_nothing_kept_it_is_unavailable_never_an_error(self):
        with _down() as get:
            r = self.client.get(self.url)
            self.client.get(self.url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {'models': [], 'source': 'unavailable', 'fetched_at': None})
        self.assertEqual(get.call_count, 1)  # not asked again on every open of the picker

    def test_a_provider_the_catalog_lists_has_no_live_list(self):
        with _serves() as get:
            self.assertEqual(
                self.client.get(f'/api/devtools/providers/{LISTED}/models/').status_code, 404
            )
            self.assertEqual(
                self.client.get('/api/devtools/providers/nope/models/').status_code, 404
            )
            self.assertEqual(
                self.client.get(f'/api/devtools/providers/{LISTED}/used/').status_code, 404
            )
        get.assert_not_called()  # fmt: skip

    def test_signed_out_is_refused(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 401)


@tag('desktop')
class UsedBeforeTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('o', 'o@t.com', 'pw')
        self.ws = workspace_for(self.user)
        self.project = mkproject(name='P', owner=self.user, execution_mode='cloud')
        self.client.force_login(self.user)

    def _used(self, **query):
        return self.client.get(f'/api/devtools/providers/{LIVE}/used/', query)

    def _ids(self):
        return [m['id'] for m in self._used(workspace_id=self.ws.id).json()['models']]

    def test_the_newest_eight_newest_first_by_workspace_or_project(self):
        for n in range(10):
            provider_models.record_use(self.ws, LIVE, f'acme/m{n}', self.user)
        body = self._used(workspace_id=self.ws.id).json()
        self.assertEqual([m['id'] for m in body['models']], [f'acme/m{n}' for n in range(9, 1, -1)])
        self.assertEqual(set(body['models'][0]), {'id', 'last_used_at'})
        self.assertEqual(self._used(project_id=self.project.id).json(), body)

    def test_using_a_model_again_moves_it_up_and_keeps_one_row(self):
        provider_models.record_use(self.ws, LIVE, 'acme/a', self.user)
        provider_models.record_use(self.ws, LIVE, 'acme/b')
        provider_models.record_use(self.ws, LIVE, 'acme/a')
        self.assertEqual(self._ids(), ['acme/a', 'acme/b'])
        # A run with nobody's name (an agent step) keeps the person who used it last.
        self.assertEqual(WorkspaceModelUse.objects.get(model='acme/a').last_used_by, self.user)
        self.assertIsNone(WorkspaceModelUse.objects.get(model='acme/b').last_used_by)
        other = User.objects.create_user('second', 's@t.com', 'pw')
        provider_models.record_use(self.ws, LIVE, 'acme/a', other)
        self.assertEqual(WorkspaceModelUse.objects.get(model='acme/a').last_used_by, other)

    def test_fifty_are_kept_a_provider_the_oldest_dropped(self):
        old = timezone.now() - timedelta(days=1)
        WorkspaceModelUse.objects.bulk_create(
            WorkspaceModelUse(workspace=self.ws, provider=LIVE, model=f'acme/m{n}',
                              last_used_at=old + timedelta(minutes=n))
            for n in range(50)
        )  # fmt: skip
        provider_models.record_use(self.ws, LIVE, 'acme/new')
        kept = set(WorkspaceModelUse.objects.values_list('model', flat=True))
        self.assertEqual(len(kept), 50)
        self.assertIn('acme/new', kept)
        self.assertNotIn('acme/m0', kept)

    def test_a_malformed_id_or_a_listed_provider_records_nothing(self):
        for model in ('noslash', 'a/has space', '', None, 'a/' + 'x' * 88, 'openrouter'):
            provider_models.record_use(self.ws, LIVE, model)
        provider_models.record_use(self.ws, LISTED, 'gpt/x')
        provider_models.record_use(None, LIVE, 'a/b')
        provider_models.record_stored(self.ws, 'anthropic/claude-x')
        provider_models.record_stored(self.ws, 'gpt-6-luna')
        provider_models.record_stored(self.ws, None)
        self.assertEqual(WorkspaceModelUse.objects.count(), 0)

    def test_a_stored_id_is_recorded_with_its_prefix_off(self):
        provider_models.record_stored(self.ws, f'{LIVE}/anthropic/claude-sonnet-4.5', self.user)
        self.assertEqual(self._ids(), ['anthropic/claude-sonnet-4.5'])

    def test_a_write_that_fails_never_reaches_the_caller(self):
        with mock.patch.object(
            WorkspaceModelUse.objects, 'update_or_create', side_effect=RuntimeError
        ):
            with self.assertLogs(provider_models.log, 'ERROR'):
                provider_models.record_use(self.ws, LIVE, 'a/b')
        # The caller's transaction is still usable.
        self.assertEqual(WorkspaceModelUse.objects.count(), 0)  # fmt: skip

    @override_settings(VARIC_HOST_TOKEN='h' * 64)
    def test_on_this_computer_each_hosted_workspace_keeps_its_own(self):
        team_link.forget()
        self.addCleanup(team_link.forget)
        team_link.push({'id': 7, 'name': 'Acme'}, None, 'offline')
        provider_models.record_use(self.ws, LIVE, 'acme/a')
        provider_models.record_use(self.ws, LIVE, 'acme/a')
        self.assertEqual(self._ids(), ['acme/a'])
        team_link.push({'id': 8, 'name': 'Beta'}, None, 'offline')
        self.assertEqual(self._ids(), [])
        provider_models.record_use(self.ws, LIVE, 'acme/a')
        self.assertEqual(WorkspaceModelUse.objects.count(), 2)

    def test_another_workspaces_list_reads_as_not_found(self):
        stranger = User.objects.create_user('x', 'x@t.com', 'pw')
        provider_models.record_use(self.ws, LIVE, 'a/b')
        self.client.force_login(stranger)
        self.assertEqual(self._used(workspace_id=self.ws.id).status_code, 404)
        self.assertEqual(self._used(project_id=self.project.id).status_code, 404)
        self.assertEqual(self._used().status_code, 404)


@tag('desktop')
class RunWritesUsedBeforeTest(TestCase):
    """The runner's job result: a run that finished on a gateway model records it."""

    def setUp(self):
        self.user = User.objects.create_user('o', 'o@t.com', 'pw')
        self.project = mkproject(name='P', owner=self.user, harness=None, github_repo='o/r')
        self.token = RunnerToken.objects.create(project=self.project)

    def _finish(self, status, model, tid='T-1'):
        run = Run.objects.create(owner=self.user, project=self.project, status=Run.Status.RUNNING,
                                 harness_config={'worker_model': model})  # fmt: skip
        ticket = DevToolsTicket.objects.create(
            id=tid, project=self.project, owner=self.user, status='in_progress',
            what_to_do='do', acceptance_criteria='ac',
        )  # fmt: skip
        job = RunJob.objects.create(run=run, ticket=ticket, owner=self.user, project=self.project,
                                    status=RunJob.Status.RUNNING)  # fmt: skip
        r = self.client.post(
            f'/api/devtools/runner/jobs/{job.id}/complete/',
            data=json.dumps({'status': status, 'error_kind': '', 'error_message': ''}),
            content_type='application/json', HTTP_AUTHORIZATION=f'Bearer {self.token.token}',
        )  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)

    def _used(self):
        return [(u.model, u.last_used_by) for u in WorkspaceModelUse.objects.all()]

    def test_a_run_that_succeeded_records_its_model(self):
        self._finish('done', f'{LIVE}/anthropic/claude-sonnet-4.5')
        self.assertEqual(self._used(), [('anthropic/claude-sonnet-4.5', self.user)])
        self.assertEqual(WorkspaceModelUse.objects.get().workspace, self.project.workspace)

    @override_settings(VARIC_HOST_TOKEN='h' * 64)
    def test_on_this_computer_it_lands_in_the_runs_own_workspace_whichever_is_active(self):
        """The runner's request has no page behind it: Acme's run ending while Beta is the
        active workspace is Acme's, and so is an agent's turn and a workflow step."""
        from agentbuilder import agent_vendor

        from .. import agents_box
        from ..models import Agent, AgentTurn

        team_link.forget()
        self.addCleanup(team_link.forget)
        type(self.project).objects.filter(pk=self.project.pk).update(cloud_workspace_id=7)
        self.project.refresh_from_db()
        team_link.push({'id': 8, 'name': 'Beta'}, None, 'offline')
        tags = lambda: list(  # noqa: E731
            WorkspaceModelUse.objects.order_by('id').values_list('model', 'cloud_workspace_id')
        )

        self._finish('done', f'{LIVE}/acme/ticket')
        self.assertEqual(tags(), [('acme/ticket', 7)])

        with mock.patch.object(agent_vendor, '_run', return_value='ok'):
            agent_vendor.run_agent(self.project, LIVE, f'{LIVE}/acme/step', '', [], {})
        self.assertEqual(tags()[1:], [('acme/step', 7)])

        agent = Agent.objects.create(
            created_by=self.user, workspace=self.project.workspace, name='A', cloud_workspace_id=7,
            provider=LIVE, model='acme/agent',
        )  # fmt: skip
        agents_box.remember_model(AgentTurn(agent=agent, settings={}, sent_by=self.user))
        self.assertEqual(tags()[2:], [('acme/agent', 7)])

    def test_a_run_that_failed_records_nothing(self):
        self._finish('failed', f'{LIVE}/anthropic/claude-sonnet-4.5')
        self.assertEqual(self._used(), [])

    def test_a_catalog_model_records_nothing(self):
        self._finish('done', 'claude-sonnet-4-5')
        self._finish('done', 'anthropic/claude-x', tid='T-2')
        self.assertEqual(self._used(), [])
