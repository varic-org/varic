"""A build from the Chrome extension runs on the project's Extension builder agent."""

import base64
import json
import os
import shutil
import tempfile
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from devtools import (
    agents,
    agents_box,
    agents_inbox,
    agents_review,
    agents_slack_in,
    agents_tools,
    box_code,
    local_box,
)
from devtools.extension import agent as extension_agent
from devtools.extension import asset_store
from devtools.extension import pr as extension_pr
from devtools.factories import give_anthropic, give_github, mkproject
from devtools.models import (
    Agent,
    AgentEvent,
    AgentTurn,
    DevToolsTicket,
    ExtensionAsset,
    ExtensionBuild,
    ExtensionToken,
    ExtensionVerdict,
    ProjectSiteOrigin,
    WorkerHost,
)
from devtools.tasks.extension import reap_stale_extension_builds

from .extension_builder_case import MODEL, picked
from .test_extension_arc import ORIGIN, entry, packet

BUILDS_URL = '/api/devtools/extension/builds/'
PR = 'https://github.com/o/r/pull/7'
Decision = ExtensionVerdict.Decision
Status = ExtensionBuild.Status


@tag('desktop')
class BuildCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('me', 'me@example.com', 'pw', is_staff=True)
        self.client.force_login(self.user)
        self.repo = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.project = mkproject(owner=self.user, name='Shop', github_repo='o/r')
        give_anthropic(self.project, validated=True)
        give_github(self.project, 'ghp_x')
        local_box.attach(self.project, str(self.repo))
        self.project.refresh_from_db()
        WorkerHost.objects.filter(pk=self.project.box.pk).update(
            last_seen_at=timezone.now(), work_kinds=['agents']
        )
        ProjectSiteOrigin.objects.create(project=self.project, origin=ORIGIN, created_by=self.user)
        _row, self.token = ExtensionToken.mint(self.user, 'Work Chrome')

    def body(self, n=2):
        marks = [f't_{i}' for i in range(1, n + 1)]
        return packet([entry(f'e_{i}', [f't_{i}']) for i in range(1, n + 1)], marks)

    def post(self, body=None):
        return self.client.post(
            BUILDS_URL, data=json.dumps(body or self.body()), content_type='application/json',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )  # fmt: skip

    def poll(self, build):
        return self.client.get(
            f'{BUILDS_URL}{build.build_id}/', HTTP_AUTHORIZATION=f'Bearer {self.token}'
        ).json()

    def started(self):
        """A build accepted and handed to the agent: (build, its turn)."""
        picked(self.project, self.user)
        with self.captureOnCommitCallbacks(execute=True):
            resp = self.post()
        self.assertEqual(resp.status_code, 202, resp.content)
        build = ExtensionBuild.objects.get()
        return build, build.agent_turn

    def keys(self, build):
        return list(ExtensionVerdict.objects.filter(build=build).values_list('entry_id', flat=True))

    def report(self, turn, build, outcome='placed'):
        results = [{'key': k, 'outcome': outcome, 'reason': 'no such element', 'commit': 'abc123'}
                   for k in self.keys(build)]  # fmt: skip
        return agents_tools.runner('report_results')(turn, 'report_results', {'results': results})

    def say(self, agent, session, text):
        """A person's message in the app: the turn it starts."""
        event = agents_inbox.post(AgentEvent.Source.APP, agent=agent, session=session, text=text,
                                  by=self.user)  # fmt: skip
        return event.turn

    def end(self, turn, status=AgentTurn.Status.DONE, error=None):
        AgentTurn.objects.filter(pk=turn.pk).update(status=AgentTurn.Status.RUNNING)
        agents.settle(turn, status, final='done', error=error)
        build = ExtensionBuild.objects.get()
        return build


class BuilderTests(BuildCase):
    def test_a_project_gets_one_builder_and_a_persons_edits_stay(self):
        agent = extension_agent.builder(self.project, self.user)
        self.assertEqual((agent.template, agent.project_id), ('extension-builder', self.project.id))
        self.assertEqual(agent.model, '')
        self.assertTrue(agent.worktree)
        self.assertIn('issues', agent.tools)
        Agent.objects.filter(pk=agent.pk).update(instructions='Mine.', model=MODEL)
        again = extension_agent.builder(self.project, self.user)
        self.assertEqual((again.pk, again.instructions, again.model), (agent.pk, 'Mine.', MODEL))
        self.assertEqual(Agent.objects.filter(template='extension-builder').count(), 1)

    def test_each_project_has_its_own(self):
        other = mkproject(owner=self.user, name='Blog')
        a, b = (extension_agent.builder(p, self.user) for p in (self.project, other))
        self.assertNotEqual(a.pk, b.pk)
        self.assertNotEqual(a.name, b.name)

    def test_it_cannot_be_deleted_or_moved_but_can_be_edited(self):
        agent = picked(self.project, self.user)
        url = f'/api/agents/{agent.id}/'
        gone = self.client.delete(url)
        self.assertEqual(gone.status_code, 400)
        self.assertEqual(gone.json()['detail'], extension_agent.KEPT)
        other = mkproject(owner=self.user, name='Blog')
        moved = self.client.patch(url, {'project_id': other.id}, 'application/json')
        self.assertEqual(moved.json()['detail'], extension_agent.STAYS)
        edited = self.client.patch(url, {'instructions': 'Be brief.'}, 'application/json')
        self.assertEqual(edited.status_code, 200, edited.content)
        agent.refresh_from_db()
        self.assertEqual(agent.instructions, 'Be brief.')

    def test_another_agent_is_deleted_as_before(self):
        self.assertEqual(extension_agent.kept(Agent(template='pr-reviewer', project_id=1)), '')

    def test_its_chats_are_not_reviewed_for_memory(self):
        build, turn = self.started()
        AgentTurn.objects.filter(pk=turn.pk).update(status=AgentTurn.Status.DONE)
        turn.refresh_from_db()
        with mock.patch.object(agents_review, '_review') as review:
            with mock.patch.object(agents_review, 'REVIEW_EVERY', 1):
                agents_review.maybe(turn)
        review.assert_not_called()


class AcceptTests(BuildCase):
    def test_no_model_picked_refuses_the_build_and_says_where_to_pick(self):
        resp = self.post()
        self.assertEqual(resp.status_code, 403)
        name = Agent.objects.get(template='extension-builder').name
        self.assertEqual(resp.json()['detail'], extension_agent.NO_MODEL.format(name=name))
        self.assertFalse(ExtensionBuild.objects.exists())

    def test_a_worker_too_old_for_the_tool_refuses_the_build(self):
        picked(self.project, self.user)
        WorkerHost.objects.filter(pk=self.project.box.pk).update(
            this_computer=False, agent_version='2.0.1'
        )
        with mock.patch.object(box_code, 'online', return_value=True):
            resp = self.post()
        self.assertEqual((resp.status_code, resp.json()['detail']), (403, extension_agent.OLD_BOX))
        self.assertIn('Reinstall', extension_agent.OLD_BOX)

    def test_a_server_that_reads_offline_in_workers_refuses_at_once_and_says_offline(self):
        picked(self.project, self.user)
        WorkerHost.objects.filter(pk=self.project.box.pk).update(
            this_computer=False, agent_version='2.0.1', last_seen_at=timezone.now()
        )
        with mock.patch.object(box_code, 'online', return_value=False):
            resp = self.post()
        self.assertEqual((resp.status_code, resp.json()['detail']),
                         (403, extension_agent.SERVER_OFFLINE))  # fmt: skip
        self.assertFalse(ExtensionBuild.objects.exists())

    def test_this_computers_worker_is_never_asked_over_the_server_channel(self):
        picked(self.project, self.user)
        with mock.patch.object(box_code, 'online', side_effect=AssertionError):
            self.assertEqual(self.post().status_code, 202)

    def test_a_build_starts_one_chat_of_the_builder_and_no_ticket(self):
        with mock.patch('agentbuilder.tasks.run_workflow_task.delay') as workflow:
            build, turn = self.started()
        workflow.assert_not_called()
        self.assertFalse(DevToolsTicket.objects.exists())
        self.assertEqual(build.status, Status.RUNNING)
        self.assertIsNone(build.stream_id)
        self.assertEqual(turn.agent.template, 'extension-builder')
        self.assertEqual(turn.origin, f'Chrome extension build #{build.pk}')
        event = AgentEvent.objects.get(source=AgentEvent.Source.EXTENSION)
        self.assertEqual((event.key, event.sent_by, event.run['approvals']),
                         (str(build.pk), self.user, 'all'))  # fmt: skip
        self.assertEqual(len(self.keys(build)), 2)
        for key in self.keys(build):
            self.assertIn(key, turn.prompt)
        self.assertIn('report_results', turn.prompt)

    def test_the_message_names_each_mark_by_its_key_and_asks_for_no_commit_trailer(self):
        build, turn = self.started()
        for key in self.keys(build):
            self.assertIn(f'Mark key: {key}', turn.prompt)
        self.assertNotIn('Varic-Mark', turn.prompt)
        self.assertNotIn('trailer', turn.prompt.lower())

    def test_no_app_running_on_this_computer_refuses_the_build(self):
        picked(self.project, self.user)
        WorkerHost.objects.filter(pk=self.project.box.pk).update(last_seen_at=None)
        resp = self.post()
        self.assertEqual((resp.status_code, resp.json()['detail']),
                         (403, extension_agent.APP_CLOSED))  # fmt: skip
        self.assertFalse(ExtensionBuild.objects.exists())

    def test_an_offline_server_refuses_the_build(self):
        picked(self.project, self.user)
        with mock.patch.object(agents, 'refusal', return_value=agents.Conflict(agents.NO_BOX)):
            resp = self.post()
        self.assertEqual((resp.status_code, resp.json()['detail']),
                         (403, extension_agent.SERVER_OFFLINE))  # fmt: skip

    def test_the_builds_chat_is_listed_under_the_builds_name(self):
        from devtools import agents_chats

        build, turn = self.started()
        chat = agents_chats.sessions(turn.agent)[0]
        self.assertEqual((chat['title'], chat['renamed']),
                         (f'Chrome extension build #{build.pk}', True))  # fmt: skip

    def test_the_run_names_the_person_who_pressed_build(self):
        from devtools import agent_usage

        self.user.first_name = 'Asha'
        self.user.save()
        build, turn = self.started()
        self.assertEqual(agents.turn_out(turn)['by'], 'Asha')
        origin = f'Chrome extension build #{build.pk}'
        self.assertEqual(agent_usage.started_by(turn, 'trigger', self.user.pk), f'You · {origin}')
        self.assertEqual(agent_usage.started_by(turn, 'trigger', None), f'Asha · {origin}')
        typed = self.say(turn.agent, None, 'hello')
        self.assertNotIn('by', agents.turn_out(typed))

    def test_dispatching_twice_starts_one_run(self):
        build, turn = self.started()
        extension_agent.start(build)
        self.assertEqual(AgentTurn.objects.count(), 1)

    def test_each_build_is_its_own_chat(self):
        _, first = self.started()
        second = self.body()
        second['build_id'] = second['idempotency_key'] = 'bld_02'
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(second).status_code, 202)
        turns = list(AgentTurn.objects.order_by('id'))
        self.assertEqual(len(turns), 2)
        self.assertNotEqual(turns[0].session, turns[1].session)

    def test_an_agent_that_cannot_start_fails_the_build_aloud(self):
        picked(self.project, self.user)
        with mock.patch('devtools.agents_inbox.post', side_effect=RuntimeError('boom')):
            with self.captureOnCommitCallbacks(execute=True):
                self.post()
        build = ExtensionBuild.objects.get()
        self.assertEqual((build.status, build.failure_reason),
                         (Status.FAILED, extension_agent.NO_START))  # fmt: skip
        self.assertFalse(ExtensionVerdict.objects.filter(decision=Decision.PENDING).exists())

    def test_an_agent_refused_once_the_build_is_accepted_fails_it_with_the_reason(self):
        picked(self.project, self.user)
        with self.captureOnCommitCallbacks() as later:
            self.assertEqual(self.post().status_code, 202)
        with mock.patch.object(agents, 'refusal', return_value=ValueError('No login is saved.')):
            for call in later:
                call()
        build = ExtensionBuild.objects.get()
        self.assertEqual(build.status, Status.FAILED)
        self.assertEqual(build.failure_reason,
                         'The agent could not finish this build: No login is saved.')  # fmt: skip
        self.assertEqual(self.poll(build)['turn_id'], build.agent_turn_id)

    def test_the_poll_names_the_agent_and_its_run(self):
        build, turn = self.started()
        body = self.poll(build)
        self.assertEqual((body['agent_id'], body['turn_id']), (turn.agent_id, turn.id))
        self.assertIsNone(body['run_id'])
        self.assertEqual(body['status'], 'running')


class TurnTests(BuildCase):
    def test_only_the_builds_turn_is_offered_the_results_tool(self):
        build, turn = self.started()
        self.assertEqual(extension_agent.groups(turn, self.project.box), ['build_report'])
        other = self.say(turn.agent, None, 'hello')
        self.assertEqual(extension_agent.groups(other, self.project.box), [])

    def test_the_worker_is_handed_the_tool_and_the_pull_request_tool(self):
        build, turn = self.started()
        spec = agents_box.spec(turn.work)
        self.assertIn('build_report', spec['varic_tools'])
        self.assertIn('report_results', spec['agent']['instructions'])
        self.assertIn('open_pull_request', spec['agent']['instructions'])
        self.assertEqual(spec['files'], [])

    def shots(self, build):
        root = tempfile.mkdtemp(prefix='extassets-')
        self.addCleanup(shutil.rmtree, root, True)
        env = mock.patch.dict(os.environ, {asset_store.ROOT_ENV: root})
        env.start()
        self.addCleanup(env.stop)
        for i in (1, 2):
            key = asset_store.key_for(self.user.id, f'a_t_{i}', 'image/webp')
            asset_store.put(key, b'shot%d' % i)
            ExtensionAsset.objects.create(
                build=build, project=self.project, owner=self.user, asset_id=f'a_t_{i}',
                media_type='image/webp', storage_key=key, size=5, verified=True,
            )  # fmt: skip

    def test_a_marks_screenshot_is_sent_with_the_message_named_after_the_mark(self):
        build, turn = self.started()
        self.shots(build)
        k1, k2 = self.keys(build)
        sent = agents_box.spec(turn.work)['files']
        self.assertEqual([f['name'] for f in sent], [f'mark-{k1}.webp', f'mark-{k2}.webp'])
        self.assertEqual(base64.b64decode(sent[0]['data']), b'shot1')

    def test_a_screenshot_past_the_cap_is_named_as_not_sent(self):
        build, turn = self.started()
        self.shots(build)
        with mock.patch.object(agents_slack_in, 'MAX_FILES', 1):
            first, second = extension_agent.files(turn)
        self.assertIn('data', first)
        self.assertEqual(second['error'], 'too many or too large to send')

    def test_the_tool_is_declared_for_the_worker(self):
        from agents_core import varic_tools

        self.assertIn('report_results', varic_tools.names(['build_report']))

    def test_results_must_cover_every_mark_and_nothing_else(self):
        build, turn = self.started()
        run = agents_tools.runner('report_results')
        k1, k2 = self.keys(build)
        for results, said in (
            ([{'key': k1, 'outcome': 'placed'}], f'no outcome for {k2}'),
            ([{'key': 'nope', 'outcome': 'placed'}], 'is not a mark key'),
            ([{'key': k1, 'outcome': 'done'}, {'key': k2, 'outcome': 'placed'}], 'placed or could'),
            ([{'key': k1, 'outcome': 'could_not_place'}, {'key': k2, 'outcome': 'placed'}], 'why'),
            ('not json', 'Give results'),
        ):
            with self.assertRaises(ValueError) as refused:
                run(turn, 'report_results', {'results': results})
            self.assertIn(said, str(refused.exception))
        self.assertEqual(ExtensionVerdict.objects.filter(decision=Decision.PENDING).count(), 2)

    def test_results_are_recorded_per_mark(self):
        build, turn = self.started()
        k1, k2 = self.keys(build)
        said = agents_tools.runner('report_results')(turn, 'report_results', {'results': json.dumps([
            {'key': k1, 'outcome': 'placed', 'commit': 'abc123'},
            {'key': k2, 'outcome': 'could_not_place', 'reason': 'no such button'},
        ])})  # fmt: skip
        self.assertEqual(said, 'Recorded: 1 placed, 1 could not be placed.')
        rows = {r.entry_id: r for r in ExtensionVerdict.objects.all()}
        self.assertEqual((rows[k1].decision, rows[k1].commit_sha), (Decision.PLACED, 'abc123'))
        self.assertEqual((rows[k2].decision, rows[k2].outcome_reason),
                         (Decision.COULD_NOT_PLACE, 'no such button'))  # fmt: skip

    def test_another_chat_cannot_report(self):
        build, turn = self.started()
        other = AgentTurn.objects.create(agent=turn.agent, session=99, prompt='x')
        with self.assertRaises(ValueError):
            extension_agent.tool(other, 'report_results', {'results': []})

    def test_the_pull_request_the_chat_opens_is_the_builds(self):
        build, turn = self.started()
        extension_agent.pr_opened(turn, PR)
        extension_agent.pr_opened(turn, 'https://github.com/o/r/pull/8')
        build.refresh_from_db()
        self.assertEqual(build.pr_url, PR)
        self.assertEqual(extension_pr.outcome(build)['pr_url'], PR)
        self.assertEqual(self.poll(build)['pr_url'], PR)


class SettleTests(BuildCase):
    def test_reported_with_a_pull_request_is_done(self):
        build, turn = self.started()
        self.report(turn, build)
        extension_agent.pr_opened(turn, PR)
        build = self.end(turn)
        self.assertEqual((build.status, build.failure_reason), (Status.DONE, ''))
        body = self.poll(build)
        self.assertEqual((body['status'], body['changed'], body['pr_url']), ('done', 2, PR))
        self.assertEqual({m['outcome'] for m in body['marks']}, {'placed'})

    def test_a_build_is_done_the_moment_its_results_and_pull_request_are_in(self):
        build, turn = self.started()
        extension_agent.pr_opened(turn, PR)
        self.assertEqual(self.poll(build)['status'], 'running')
        self.report(turn, build)
        body = self.poll(build)
        self.assertEqual((body['status'], body['changed'], body['pr_url']), ('done', 2, PR))
        self.assertEqual(self.end(turn, AgentTurn.Status.FAILED, error='late').status, Status.DONE)

    def test_changes_reported_before_the_pull_request_wait_for_it(self):
        build, turn = self.started()
        self.report(turn, build)
        self.assertEqual(self.poll(build)['status'], 'running')
        extension_agent.pr_opened(turn, PR)
        self.assertEqual(self.poll(build)['status'], 'done')

    def test_a_worker_that_stopped_answering_is_said_plainly(self):
        build, turn = self.started()
        build = self.end(turn, AgentTurn.Status.FAILED, error=agents_box.BOX_LOST)
        self.assertEqual((build.status, build.failure_reason),
                         (Status.FAILED, extension_agent.WORKER_LOST))  # fmt: skip

    def test_nothing_placed_needs_no_pull_request(self):
        build, turn = self.started()
        self.report(turn, build, 'could_not_place')
        self.assertEqual(self.end(turn).status, Status.DONE)

    def test_changes_without_a_pull_request_fail(self):
        build, turn = self.started()
        self.report(turn, build)
        build = self.end(turn)
        self.assertEqual((build.status, build.failure_reason),
                         (Status.FAILED, extension_agent.NO_PR))  # fmt: skip

    def test_no_report_fails_and_every_mark_says_no_outcome(self):
        build, turn = self.started()
        build = self.end(turn)
        self.assertEqual((build.status, build.failure_reason),
                         (Status.FAILED, extension_agent.NO_REPORT))  # fmt: skip
        self.assertEqual({m['outcome'] for m in self.poll(build)['marks']}, {'no_outcome'})

    def test_a_failed_run_says_why(self):
        build, turn = self.started()
        build = self.end(turn, AgentTurn.Status.FAILED, error='The model said no.')
        self.assertEqual(build.status, Status.FAILED)
        self.assertEqual(build.failure_reason,
                         'The agent could not finish this build: The model said no.')  # fmt: skip

    def test_a_stopped_run_says_so(self):
        build, turn = self.started()
        build = self.end(turn, AgentTurn.Status.CANCELLED)
        self.assertEqual((build.status, build.failure_reason),
                         (Status.FAILED, extension_agent.STOPPED))  # fmt: skip

    def test_a_later_message_in_the_chat_does_not_reopen_the_build(self):
        build, turn = self.started()
        self.report(turn, build, 'could_not_place')
        self.end(turn)
        more = self.say(turn.agent, turn.session, 'and the footer')
        self.assertIsNone(extension_agent.build_of(more))
        self.assertEqual(extension_agent.groups(more, self.project.box), [])

    def test_a_build_nobody_finished_in_a_day_fails_and_its_run_is_stopped(self):
        build, turn = self.started()
        ExtensionBuild.objects.filter(pk=build.pk).update(
            created_at=timezone.now() - timedelta(hours=25)
        )
        reap_stale_extension_builds()
        build.refresh_from_db()
        turn.refresh_from_db()
        self.assertEqual(build.status, Status.FAILED)
        self.assertIn(build.failure_reason, (extension_agent.TIMED_OUT, extension_agent.STOPPED))
        self.assertNotIn(turn.status, agents.ACTIVE)

    def test_a_young_build_is_left_alone(self):
        build, turn = self.started()
        reap_stale_extension_builds()
        build.refresh_from_db()
        self.assertEqual(build.status, Status.RUNNING)
