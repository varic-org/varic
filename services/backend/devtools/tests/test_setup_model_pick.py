"""The model setup runs on, picked per project (R732, amends R531): set through the capture path
both planes serve, kept across runs and Forget, served by `/setup/status/` with the models this
plane can run, refused while a run is live, honoured by the box's credential and by every gate.

Run: infra/scripts/backend_tests.sh devtools.tests.test_setup_model_pick
"""

from unittest import mock

from .. import llm_tokens, setup_models, setup_pick
from ..models import HostWork, ProjectCredential, ProjectSetupRecipe
from .test_setup_box_talk import BoxTalkCase

PICK = 'claude-opus-4-8'
OTHER_VENDOR = 'gpt-5.6-terra'
GATEWAY = 'openrouter/anthropic/claude-sonnet-4.5'
TYPED = 'anthropic/claude-next-preview'


class TestThePick(BoxTalkCase):
    def pick(self, model):
        return self.press({'setup_model': model})

    def credential(self, work_id):
        return self._box('get', f'/work/{work_id}/credential/').json()

    def stored(self):
        return (
            ProjectSetupRecipe.objects.filter(project=self.project)
            .values_list('setup_model', flat=True)
            .first()
            or ''
        )

    def test_unpicked_it_shows_the_model_setup_would_run_and_a_read_stores_nothing(self):
        block = self.status()['setup_model']
        default = setup_models.default(self.project)['model']
        self.assertTrue(default)
        self.assertEqual(block['picked'], default)
        self.assertNotIn('resolved', block)
        self.assertNotIn('no_ai', block)
        self.assertIn(PICK, [m['id'] for m in block['models']])
        self.assertIn('anthropic', block['connected'])
        self.assertEqual(block['missing'], '')
        self.assertEqual(self.stored(), '', 'a GET never writes')

    def test_a_pick_is_saved_and_the_box_runs_exactly_it_with_no_step_up(self):
        res = self.pick(PICK)
        self.assertEqual(res.status_code, 202, res.content)
        self.assertEqual(res.json()['setup_model'], PICK)
        self.assertEqual(self.status()['setup_model']['picked'], PICK)
        self.press()
        cred = self.credential(self.claim()['work_id'])
        self.assertEqual(cred['setup_model'], PICK)
        self.assertNotIn('setup_stronger', cred)

    def test_the_default_follows_the_projects_ai_until_a_run_fixes_it(self):
        default = setup_models.default(self.project)['model']
        self.press()
        self.assertEqual(self.stored(), default)
        cred = self.credential(self.claim()['work_id'])
        self.assertEqual(cred['setup_model'], default)
        self.assertNotIn('setup_stronger', cred)
        with mock.patch.object(
            setup_models, 'default', return_value={'provider': 'openai', 'model': OTHER_VENDOR}
        ):
            self.assertEqual(self.status()['setup_model']['picked'], default, 'fixed at the run')

    def test_before_any_run_the_default_moves_with_the_projects_ai(self):
        with mock.patch.object(
            setup_models, 'default', return_value={'provider': 'openai', 'model': OTHER_VENDOR}
        ):
            self.assertEqual(self.status()['setup_model']['picked'], OTHER_VENDOR)
        self.assertEqual(self.stored(), '')

    def test_there_is_no_project_default_to_pick(self):
        self.assertEqual(self.pick('').status_code, 400)

    def test_no_ai_and_no_pick_shows_nothing_and_cannot_run(self):
        from ..api.core_harness import NO_MODEL

        with mock.patch.object(setup_models, '_writer', return_value=''):
            self.assertEqual(self.status()['setup_model']['picked'], '')
            self.assertEqual(setup_models.refusal(self.project), NO_MODEL)
            self.assertEqual(self.press().status_code, 400)
        self.assertEqual(self.stored(), '')

    def test_it_survives_forget(self):
        self.pick(PICK)
        self.page.post(f'/api/devtools/setup/forget/?project_id={self.project.id}')
        self.assertEqual(self.status()['setup_model']['picked'], PICK)

    def test_a_model_this_plane_cannot_run_is_refused(self):
        self.assertEqual(self.pick('not-a-model').status_code, 400)
        self.assertEqual(self.pick(7).status_code, 400)
        self.assertEqual(self.stored(), '')

    def test_refused_while_a_run_works_and_unchanged(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status={'state': 'working'})
        res = self.pick(PICK)
        self.assertEqual(res.status_code, 409)
        self.assertIn('Stop it to switch', res.json()['detail'])
        self.assertNotEqual(self.stored(), PICK)

    def test_refused_while_a_question_waits_or_a_stop_lands(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status={'state': 'waiting_for_you'})
        self.assertEqual(self.pick(PICK).status_code, 409)
        self.beat(unit['work_id'], status={'state': 'done'})
        HostWork.objects.filter(pk=unit['work_id']).update(cancel_requested=True)
        self.assertEqual(self.pick(PICK).status_code, 409)

    def test_in_done_it_is_saved_for_the_next_run_and_the_session_is_left_alone(self):
        self.press()
        unit = self.claim()
        self.beat(unit['work_id'], status={'state': 'done'})
        res = self.pick(PICK)
        self.assertEqual(res.status_code, 202, res.content)
        self.assertTrue(res.json()['next_run'])
        work = HostWork.objects.get(pk=unit['work_id'])
        self.assertIn(work.state, (HostWork.State.RUNNING,))
        self.assertFalse(work.cancel_requested)
        self.assertEqual(work.inbox, [], 'nothing is handed to the open session')
        self.assertEqual(ProjectSetupRecipe.objects.get(project=self.project).setup_model, PICK)

    def test_a_pick_without_its_key_says_so_and_never_falls_back(self):
        self.assertEqual(self.pick(OTHER_VENDOR).status_code, 202)
        block = self.status()['setup_model']
        self.assertNotIn('openai', block['connected'])
        self.assertIn('OpenAI', block['missing'])
        self.press()
        self.assertEqual(
            self.client.get(
                '/api/devtools/host/next-work/?kinds=setup',
                HTTP_AUTHORIZATION=f'Bearer {self.box.bearer}',
            ).status_code,
            204,
            'a Claude key that happens to be stored is not spent on an OpenAI pick',
        )
        held = HostWork.objects.get(project=self.project)
        self.assertIn('OpenAI', held.reason)

    def test_a_box_under_the_proxy_is_offered_only_the_vendors_it_carries(self):
        with mock.patch.object(llm_tokens, 'PROXIED', ('anthropic',)):
            block = self.status()['setup_model']
            self.assertEqual({m['provider'] for m in block['models']}, {'anthropic'})
            self.assertEqual(self.pick(OTHER_VENDOR).status_code, 400)

    def test_the_checklist_judges_the_pick_not_the_projects_ai(self):
        from .. import readiness

        self.pick(OTHER_VENDOR)
        step = next(s for s in readiness.readiness(self.project)['steps'] if s['key'] == 'setup')
        self.assertEqual(step['state'], 'blocked')
        self.assertIn('OpenAI', step['reason'])


class TestWhatThePickerMayOffer(BoxTalkCase):
    """The picker offers only what the server takes: the list, a gateway's model, an exact
    vendor id -- each on a provider setup can run on here."""

    def pick(self, model):
        return self.press({'setup_model': model})

    def with_openrouter(self):
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.extra_provider_keys = {'openrouter': 'sk-or-v1-fixture'}
        cred.save()

    def test_a_gateways_model_is_taken_and_its_key_counts_as_connected(self):
        self.with_openrouter()
        self.assertEqual(self.pick(GATEWAY).status_code, 202)
        block = self.status()['setup_model']
        self.assertIn('openrouter', block['runnable'])
        self.assertIn('openrouter', block['connected'])
        self.assertEqual(block['missing'], '')

    def test_an_exact_vendor_id_is_taken(self):
        self.assertEqual(self.pick(TYPED).status_code, 202)
        self.assertEqual(self.status()['setup_model']['picked'], TYPED)

    def test_a_typed_id_pasted_with_its_prefix_twice_is_kept_once(self):
        self.assertEqual(self.pick('anthropic/' + TYPED).status_code, 202)
        self.assertEqual(self.status()['setup_model']['picked'], TYPED)

    def test_neither_is_taken_for_a_provider_this_plane_cannot_reach(self):
        with mock.patch.object(llm_tokens, 'PROXIED', ('anthropic',)):
            self.assertNotIn('openrouter', self.status()['setup_model']['runnable'])
            self.assertEqual(self.pick(GATEWAY).status_code, 400)
            self.assertEqual(self.pick('openai/gpt-next').status_code, 400)
        self.assertEqual(self.pick('endpoint/untested').status_code, 400)

    def test_a_pick_the_catalog_dropped_says_it_is_gone(self):
        ProjectSetupRecipe.objects.create(project=self.project, setup_model='claude-retired-1')
        self.assertEqual(self.status()['setup_model']['missing'], setup_pick.GONE)
        self.assertEqual(setup_models.refusal(self.project), setup_pick.GONE)
