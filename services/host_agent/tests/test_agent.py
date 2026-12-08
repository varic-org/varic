"""Run: PYTHONPATH=services python -m unittest host_agent.tests.test_agent -v"""

import logging
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from host_agent import agent_unit, config, probe, setup_unit, work
from host_agent.client import Client, Refused
from host_agent.main import Agent
from setup_engine import container
from setup_engine.inbox import Inbox

CFG = config.Config(url='https://uat.varic.ai', token='t' * 8, name='ci-box-1')
DOCKER = container.Runtime(bin='docker', version='28.4.0')
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


class FakeClient:
    def __init__(self, work_rows=(), settings=None):
        self.rows = list(work_rows)
        self.posted = []
        self.progress_calls = []
        self.settings = settings or {
            'enabled': True,
            'work_kinds': ['setup'],
            'max_concurrent': 1,
            'poll_interval_s': 5,
            'observed_interval_s': 60,
        }

    def with_retry(self, fn, *, what=''):
        return fn()

    def observed(self, payload):
        self.observed_payload = payload
        return self.settings

    def next_work(self, kinds):
        return self.rows.pop(0) if self.rows else None

    def credential(self, work_id):
        return {
            'anthropic_key': 'sk-ant-x',
            'github_token': '',
            'app_env': {},
            'setup_model': 'claude-sonnet-4-6',
        }

    def progress(self, work_id, *, seq, frames, phase=''):
        self.progress_calls.append((work_id, seq, phase))
        return {'cancel': False}

    def result(self, work_id, payload):
        self.posted.append((work_id, payload))
        return {'stored': bool(payload.get('ok'))}


class FakeConversation:
    def __init__(self, agent, workspace, **kw):
        self.agent, self.workspace, self.kw = agent, workspace, kw
        self.cancel = kw['cancel']
        self.inbox = Inbox(kw.get('on_event'), hold_s=5, approved=kw.get('approved'))
        self.state, self.shell = 'working', None  # no shell: nothing to snapshot (`live`)
        self.said: list = []
        self.secrets: list = []

    def run(self, first='', *, echo=False, secrets=(), kept=()):
        self.secrets.extend(secrets)
        out = self.agent(note=first, echo=echo, consent=self.inbox.consent, conv=self, **self.kw)
        self.state = 'stopped' if self.cancel.is_set() else 'paused'
        return out

    def say(self, text, secrets=(), kept=()):
        self.secrets.extend(secrets)
        self.said.append(text)
        self.inbox.say(text)

    def answer(self, ask_id, value, secrets=(), kept=()):
        return self.inbox.answer(ask_id, value)

    def set_autonomy(self, value):
        self.inbox.auto = value == 'auto'

    def stop(self):
        self.cancel.set()
        self.inbox.wake()


def conversation_of(agent):
    return mock.patch(
        'setup_engine.conversation.Conversation',
        side_effect=lambda workspace, **kw: FakeConversation(agent, workspace, **kw),
    )


class TestConfig(unittest.TestCase):
    def test_a_missing_token_is_named_at_startup_not_at_the_first_401(self):
        with self.assertRaises(config.Misconfigured) as caught:
            config.from_env({'VARIC_URL': 'https://x'})
        self.assertIn('VARIC_HOST_TOKEN', str(caught.exception))
        self.assertIn('/etc/varic-host/host.env', str(caught.exception))

    def test_the_base_url_is_the_api_root(self):
        self.assertEqual(
            config.from_env({'VARIC_URL': 'https://uat.varic.ai/', 'VARIC_HOST_TOKEN': 'x'}).base,
            'https://uat.varic.ai/api/devtools',
        )


class TestRefusalsAreSpoken(unittest.TestCase):
    def _agent(self, **settings):
        client = FakeClient(settings=settings or None)
        agent = Agent(CFG, client=client, runtime=DOCKER)
        agent.settings = client.settings
        return agent, client

    def test_a_disabled_box_says_so_rather_than_polling_into_silence(self):
        agent, _ = self._agent(enabled=False, work_kinds=['setup'])
        with self.assertLogs('varic.host_agent', level='INFO') as caught:
            self.assertFalse(agent.tick())
        self.assertIn('switched off', ' '.join(caught.output))

    def test_a_kind_the_control_plane_will_not_grant_is_named(self):
        agent, _ = self._agent(enabled=True, work_kinds=['tickets'])
        with self.assertLogs('varic.host_agent', level='INFO') as caught:
            self.assertFalse(agent.tick())
        self.assertIn('does not let this worker serve', ' '.join(caught.output))

    def test_the_disk_floor_refuses_before_a_build_dies_halfway(self):
        agent, _ = self._agent(enabled=True, work_kinds=['setup'])
        with (
            mock.patch.object(config, 'free_gb', return_value=1),
            self.assertLogs('varic.host_agent', level='ERROR') as caught,
        ):
            self.assertFalse(agent.tick())
        self.assertIn('below the', ' '.join(caught.output))

    def test_the_kinds_asked_for_are_the_intersection_of_both_sides(self):
        cfg = config.Config(url='https://x', token='y', name='b', kinds=('setup', 'builds'))
        agent = Agent(cfg, client=FakeClient(), runtime=DOCKER)
        agent.settings = {'enabled': True, 'work_kinds': ['builds', 'tickets']}
        self.assertEqual(agent.kinds(), ['builds'])

    def test_a_box_with_no_runtime_refuses_and_says_which_to_install(self):
        agent = Agent(CFG, client=FakeClient(), runtime=None)
        with (
            mock.patch.object(container, 'detect', return_value=None),
            self.assertLogs('varic.host_agent', level='ERROR') as caught,
        ):
            self.assertEqual(agent.run(), 2)
        self.assertIn('docker or podman', ' '.join(caught.output))


class TestReporting(unittest.TestCase):
    def test_observed_carries_what_was_measured_and_nothing_it_was_told(self):
        client = FakeClient()
        Agent(CFG, client=client, runtime=DOCKER).report(isolation={'ok': True})
        sent = client.observed_payload
        self.assertEqual(sent['container_runtime'], 'docker')
        self.assertEqual(sent['workspace_root'], CFG.workspace_root)
        for owned_by_the_control_plane in ('name', 'enabled', 'work_kinds', 'max_concurrent'):
            self.assertNotIn(owned_by_the_control_plane, sent)

    def test_the_box_reports_the_release_its_server_is(self):
        client = FakeClient()
        Agent(CFG, client=client, runtime=DOCKER).report()
        with open(os.path.join(ROOT, 'VERSION')) as fh:
            self.assertEqual(client.observed_payload['agent_version'], fh.read().strip())

    def test_the_installers_record_names_the_release_else_the_tree_does(self):
        with tempfile.TemporaryDirectory() as tmp:
            record, tree = os.path.join(tmp, 'versions'), os.path.join(tmp, 'VERSION')
            self.assertEqual(config.release_version(record, tree), '')
            with open(tree, 'w') as fh:
                fh.write('1.5.1\n')
            self.assertEqual(config.release_version(record, tree), '1.5.1')
            with open(record, 'w') as fh:
                fh.write('runner=abc\nrelease=1.5.2\n')
            self.assertEqual(config.release_version(record, tree), '1.5.2')
            self.assertEqual(config.runner_version(record), 'abc')

    def test_a_heartbeat_with_no_probe_does_not_restate_a_stale_measurement(self):
        client = FakeClient()
        Agent(CFG, client=client, runtime=DOCKER).report()
        self.assertNotIn('isolation', client.observed_payload)

    def test_the_cadence_comes_from_the_control_plane(self):
        client = FakeClient()
        client.settings = {**client.settings, 'poll_interval_s': 17, 'observed_interval_s': 99}
        agent = Agent(CFG, client=client, runtime=DOCKER)
        agent.report()
        self.assertEqual(agent._poll_s, 17)
        self.assertEqual(agent._observed_s, 99)


def _answer(raises, out):
    if raises is not None:
        raise raises
    return out or {}


class TestRunUnit(unittest.TestCase):
    ROW = {
        'work_id': 7,
        'kind': 'setup',
        'project_id': 3,
        'github_repo': 'o/acme',
        'default_branch': 'main',
        'ref': '',
        'image': '',
    }

    def _run(
        self, agent_out=None, raises=None, credential=None, checkout=None, cli='/usr/bin/claude'
    ):
        client = FakeClient()
        if credential is not None:
            client.credential = lambda work_id: credential
        self.capture = None
        with (
            mock.patch.object(
                work, 'checkout', side_effect=checkout, return_value=('/tmp/ws', 'c0ffee')
            ),
            mock.patch.object(setup_unit.shutil, 'which', return_value=cli),
            mock.patch.object(setup_unit.shutil, 'rmtree'),
            mock.patch.object(setup_unit.cage, 'CageMachine'),
            mock.patch.object(setup_unit.cage, 'summary', return_value={'where': 'cage'}),
            mock.patch.dict(
                sys.modules,
                {
                    'llm_core.harnesses.claude.auth': mock.MagicMock(
                        ApiKey=lambda k, base_url='', config_dir='', cli_path='': (
                            k,
                            base_url,
                            cli_path,
                        )
                    ),
                },
            ),
            conversation_of(lambda **_k: _answer(raises, agent_out)) as capture,
        ):
            self.capture = capture
            try:
                work.run_unit(CFG, client, self.ROW, runtime=DOCKER, user='1001:1001')
            except Exception:
                if raises is None:
                    raise
        return client

    def test_a_good_run_posts_a_recordable_result(self):
        client = self._run(
            {
                'runbook': '# run it',
                'verified': True,
                'commands': [{'argv': ['npm', 'ci']}],
                'end_check': [{'kind': 'http_ok'}],
            }
        )
        _work_id, payload = client.posted[-1]
        self.assertTrue(payload['ok'])
        self.assertTrue(payload['verified'])
        self.assertEqual(payload['plan']['commands'], [{'argv': ['npm', 'ci']}])
        self.assertEqual(payload['commit'], 'c0ffee')

    def test_a_job_token_runs_the_agent_through_varics_llm_proxy(self):
        self._run(
            credential={
                'anthropic_key': '',
                'setup_model': 'claude-sonnet-4-6',
                'llm_token': 'vjt_job',
                'llm_base_urls': {'anthropic': 'https://varic.test/llm/anthropic'},
                'github_token': '',
                'app_env': {},
            }
        )
        self.assertEqual(
            self.capture.call_args.kwargs['oauth_token'],
            ('vjt_job', 'https://varic.test/llm/anthropic', '/usr/bin/claude'),
        )

    def test_the_agent_runs_on_the_installers_claude_not_the_sdks_bundled_one(self):
        self._run()
        self.assertEqual(self.capture.call_args.kwargs['oauth_token'][2], '/usr/bin/claude')

    def test_the_setup_workspace_is_made_under_the_workspace_root_never_tmp(self):
        self._run()
        scratch = self.capture.call_args.kwargs['scratch_root']
        self.assertTrue(scratch.startswith(CFG.workspace_root + os.sep), scratch)
        self.assertEqual(scratch, os.path.join(CFG.workspace_root, '3', 'wt'))

    def test_a_box_fault_is_varics_fault_never_a_wall_the_person_must_fix(self):
        client = self._run(
            raises=setup_unit.cage.BoxFault('the container sees an empty project folder')
        )
        _work_id, payload = client.posted[-1]
        self.assertEqual(payload['error_kind'], 'box_fault')
        self.assertNotIn('blocked', payload)
        self.assertIn('empty project folder', payload['error'])
        self.assertIn('not with your project', payload['error'])

    def test_a_refused_model_call_is_reported_with_its_fix(self):
        from llm_core.runtime.scrub import AuthoredRefusal

        client = self._run(raises=AuthoredRefusal('Anthropic … out of API credit. Top up.'))
        _work_id, payload = client.posted[-1]
        self.assertEqual(payload['error_kind'], 'model_refused')
        self.assertIn('out of API credit', payload['error'])

    def test_a_box_with_no_claude_cli_is_a_box_fault_before_any_clone(self):
        client = self._run(cli=None)
        _work_id, payload = client.posted[-1]
        self.assertEqual(payload['error_kind'], 'box_fault')
        self.assertIn('Claude CLI was not found on this worker', payload['error'])
        self.capture.assert_not_called()

    def test_a_blocked_run_posts_the_agents_own_sentence_as_a_wall(self):
        client = self._run({'blocked_by': 'This needs DATABASE_URL to boot.'})
        _work_id, payload = client.posted[-1]
        self.assertFalse(payload['ok'])
        self.assertTrue(payload['blocked'])
        self.assertEqual(payload['error'], 'This needs DATABASE_URL to boot.')

    def test_a_crash_still_posts_a_sentence_rather_than_a_traceback(self):
        client = self._run(raises=RuntimeError('no such file or directory'))
        _work_id, payload = client.posted[-1]
        self.assertFalse(payload['ok'])
        self.assertNotIn('no such file', payload['error'])
        self.assertIn('stopped before it finished', payload['error'])

    def test_a_box_missing_part_of_varic_names_it_rather_than_a_generic_stop(self):
        missing = ModuleNotFoundError("No module named 'integrations'", name='integrations')
        client = self._run(raises=missing)
        _work_id, payload = client.posted[-1]
        self.assertFalse(payload['ok'])
        self.assertEqual(payload['error_kind'], 'box_incomplete')
        self.assertIn('(integrations)', payload['error'])
        self.assertIn('install command', payload['error'])

    def test_a_clone_that_fails_is_a_failed_setup_with_git_s_reason(self):
        why = "remote: Repository not found.\nfatal: repository 'https://github.com/o/acme.git/' not found"
        client = self._run(checkout=work.CloneFailed(why))
        self.assertEqual(len(client.posted), 1)
        _work_id, payload = client.posted[-1]
        self.assertEqual(payload, {'ok': False, 'error': why, 'error_kind': 'clone_failed'})
        self.capture.assert_not_called()

    def test_the_run_beats_before_it_does_anything_slow(self):
        client = self._run({'runbook': 'x', 'verified': True})
        self.assertTrue(client.progress_calls)
        self.assertEqual(client.progress_calls[0][2], 'cloning')
        seqs = [seq for _id, seq, _phase in client.progress_calls]
        self.assertEqual(seqs, sorted(set(seqs)), 'the seq is not monotonic')


class TestAConversationWaitingForThePersonHoldsNoSlot(unittest.TestCase):
    def test_only_a_working_conversation_counts_against_the_cap(self):
        agent = Agent(CFG, client=FakeClient(), runtime=DOCKER)
        hold = threading.Event()
        thread = threading.Thread(target=hold.wait, daemon=True)
        thread.start()
        self.addCleanup(lambda: (hold.set(), thread.join(2)))
        agent._setups[thread] = 7
        conv = mock.Mock(state='working')
        setup_unit.LIVE[7] = conv
        self.addCleanup(setup_unit.LIVE.pop, 7, None)
        self.assertEqual(agent.in_flight(), 1)
        for resting in ('waiting_for_you', 'done'):
            conv.state = resting
            self.assertEqual(agent.in_flight(), 0, resting)
        conv.state = 'working'
        self.assertEqual(agent.in_flight(), 1)

    def test_a_unit_still_cloning_counts(self):
        agent = Agent(CFG, client=FakeClient(), runtime=DOCKER)
        hold = threading.Event()
        thread = threading.Thread(target=hold.wait, daemon=True)
        thread.start()
        self.addCleanup(lambda: (hold.set(), thread.join(2)))
        agent._setups[thread] = 8
        self.assertEqual(agent.in_flight(), 1)


class TestAgentTurnsHaveTheirOwnSlots(unittest.TestCase):
    def test_a_full_box_still_takes_agent_turns_up_to_their_slots(self):
        cfg = config.Config(url='https://x', token='y', name='b', kinds=('setup', 'agents'))
        rows = [{'work_id': i, 'kind': 'agents', 'project_id': 1} for i in range(1, 9)]
        client = FakeClient(rows)
        asked = []
        claim = client.next_work
        client.next_work = lambda kinds: (
            asked.append(kinds),
            claim(kinds) if 'agents' in kinds else None,
        )[1]
        agent = Agent(cfg, client=client, runtime=DOCKER)
        hold = threading.Event()
        self.addCleanup(hold.set)
        setup = threading.Thread(target=hold.wait, daemon=True)
        setup.start()
        agent._setups[setup] = 7
        with mock.patch.object(agent_unit, 'run', side_effect=lambda *a, **k: hold.wait()):
            for _ in range(agent_unit.SLOTS):
                self.assertTrue(agent.tick())
            self.assertFalse(agent.tick(), 'an agent turn was claimed past its slots')
        self.assertEqual(asked, [['agents', 'check']] * agent_unit.SLOTS + [['check']])


class TestWorkWithNoProject(unittest.TestCase):
    def test_the_box_says_it_runs_work_with_no_project(self):
        http = mock.Mock()
        http.request.return_value = mock.Mock(status_code=204)
        Client(CFG, session=http).next_work(['agents'])
        params = http.request.call_args.kwargs['params']
        self.assertEqual((params['protocol'], params['caps']), (2, 'projectless'))

    def test_a_claimed_turn_with_no_project_is_run(self):
        cfg = config.Config(url='https://x', token='y', name='b', kinds=('agents',))
        settings = {'enabled': True, 'work_kinds': ['agents'], 'max_concurrent': 1}
        client = FakeClient([{'work_id': 5, 'kind': 'agents', 'project_id': None}], settings)
        agent = Agent(cfg, client=client, runtime=DOCKER)
        agent.settings = settings
        ran = threading.Event()
        with mock.patch.object(agent_unit, 'run', side_effect=lambda *a, **k: ran.set()):
            self.assertTrue(agent.tick())
            self.assertTrue(ran.wait(2))


class TestTheProbeSaysWhetherCagesAreGuarded(unittest.TestCase):
    def _probe(self, network):
        out = 'START ROOT_READONLY TMP_WRITABLE HOME_WRITABLE WORKSPACE_WRITABLE max'
        with (
            mock.patch.object(probe, '_run', return_value=(0, out)),
            mock.patch.object(probe, '_tool_versions', return_value={}),
            mock.patch.object(probe.cage_net, 'network', return_value=network),
            mock.patch.object(probe, '_free_gb', return_value=50),
            mock.patch.object(probe, '_probe_dir', return_value=None),
        ):
            return probe.run(CFG, DOCKER)

    def test_a_box_without_the_egress_guard_reports_it(self):
        self.assertFalse(self._probe('')['egress_guard'])
        self.assertTrue(self._probe('varic-setup-cage')['egress_guard'])

    def test_two_probes_at_once_do_not_share_a_container_name(self):
        out = 'START ROOT_READONLY TMP_WRITABLE HOME_WRITABLE WORKSPACE_WRITABLE max'
        names = []

        def run(argv, timeout=None):
            names.append(argv[argv.index('--name') + 1])
            return 0, out

        with (
            mock.patch.object(probe, '_run', side_effect=run),
            mock.patch.object(probe, '_tool_versions', return_value={}),
            mock.patch.object(probe.cage_net, 'network', return_value=''),
            mock.patch.object(probe, '_free_gb', return_value=50),
            mock.patch.object(probe, '_probe_dir', return_value=None),
        ):
            probe.run(CFG, DOCKER)
            probe.run(CFG, DOCKER)
        self.assertEqual(len(set(names)), 2)


class TestClientRetry(unittest.TestCase):
    def test_a_refusal_is_never_retried(self):
        client = Client(CFG, session=mock.MagicMock())
        calls = []

        def refuse():
            calls.append(1)
            raise Refused(409, 'not yours')

        with self.assertRaises(Refused):
            client.with_retry(refuse, what='x')
        self.assertEqual(len(calls), 1)

    def test_a_revoked_token_is_logged_with_what_to_do_about_it(self):
        session = mock.MagicMock()
        session.request.return_value = mock.Mock(
            status_code=401, content=b'{}', json=lambda: {'detail': 'nope'}, text='nope'
        )
        client = Client(CFG, session=session)
        with (
            self.assertLogs('varic.host_agent', level='ERROR') as caught,
            self.assertRaises(Refused),
        ):
            client.assignments()
        joined = ' '.join(caught.output)
        self.assertIn('Settings -> Workers', joined)
        self.assertIn(CFG.url, joined)


if __name__ == '__main__':
    logging.disable(logging.NOTSET)
    unittest.main()
