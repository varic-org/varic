"""A workstream built by chatting: it is one chat of the project's hidden builder agent, on this
computer or a cloud box alike. The box sends each saved step with its patches, so reads never
call it; Revert and Ship are box jobs, and Ship ends in one pull request.

infra/scripts/backend_tests_sqlite.sh devtools.tests.test_workstream_chat
"""

from unittest import mock

from agents_core import worktree_git

from .. import (
    agents,
    agents_box,
    agents_inbox,
    agents_issues,
    agents_review,
    trackers,
    workstream_chat,
)
from ..factories import attach_box, give_anthropic, mkproject
from ..models import (
    Agent,
    AgentStep,
    AgentTurn,
    HostWork,
    ProjectCredential,
    RunSession,
    WorkerHost,
)
from .workstream_chat_case import API, PR, ChatCase, _Resp


class ChatBuiltWorkstream(ChatCase):
    def test_it_is_a_chat_of_a_hidden_agent(self):
        one, two = self.create().json(), self.create(name='Other').json()
        self.assertEqual(one['build']['agent_id'], two['build']['agent_id'])
        self.assertNotEqual(one['build']['session'], two['build']['session'])
        self.assertEqual(one['build'], {**one['build'], 'shipped': None, 'ships': 'branch',
                                        'busy': None, 'error': ''})  # fmt: skip
        agent = Agent.objects.get(pk=one['build']['agent_id'])
        self.assertTrue(agent.worktree and not agent.sandbox)
        self.assertEqual(self.client.get('/api/agents/').json(), [])
        self.assertTrue(workstream_chat.is_chat(agent, one['build']['session']))
        self.assertFalse(workstream_chat.is_chat(agent, 99))

    def test_the_list_says_which_workstream_is_working_or_waits_for_an_approval(self):
        one, two = self.create().json(), self.create(name='Other').json()
        self.assertIsNone(self.mine(one)['activity'])
        agent = Agent.objects.get(pk=one['build']['agent_id'])
        turn = AgentTurn.objects.create(agent=agent, session=one['build']['session'], prompt='go', status='running')  # fmt: skip
        self.assertEqual(
            (self.mine(one)['activity'], self.mine(two)['activity']), ('working', None)
        )
        AgentStep.objects.create(
            turn=turn, seq=1, kind='approval', name='Bash', payload={'id': 'a1'}
        )
        self.assertEqual(self.mine(one)['activity'], 'waiting')
        AgentStep.objects.create(turn=turn, seq=2, kind='approval_result', name='Bash', payload={'id': 'a1'})  # fmt: skip
        self.assertEqual(self.mine(one)['activity'], 'working')
        AgentTurn.objects.filter(pk=turn.pk).update(status='done')
        self.assertIsNone(self.mine(one)['activity'])

    def test_on_this_computer_a_turn_runs_unsandboxed_from_the_workstreams_branch(self):
        stream = self.create(target_branch='main').json()
        build = stream['build']
        agent = Agent.objects.get(pk=build['agent_id'])
        turn = agents_inbox.post(agents_inbox.Source.APP, agent=agent, session=build['session'],
                                 text='go').turn  # fmt: skip
        spec = agents_box.spec(turn.work)
        self.assertEqual((spec['agent']['sandbox'], spec['checkpoint']), (False, True))
        self.assertEqual(spec['start'][0], stream['base_branch'])
        self.assertEqual(spec['folder'], str(self.repo))

    def test_only_a_workstreams_turn_gets_the_projects_variables(self):
        cred, _ = ProjectCredential.objects.get_or_create(project=self.project)
        cred.app_env = {'DATABASE_URL': 'postgres://x'}
        cred.save()
        build = self.create().json()['build']
        agent = Agent.objects.get(pk=build['agent_id'])
        source = agents_inbox.Source.APP
        turn = agents_inbox.post(source, agent=agent, session=build['session'], text='go').turn
        self.assertEqual(agents_box.spec(turn.work)['app_env'], {'DATABASE_URL': 'postgres://x'})
        plain = Agent.objects.create(workspace=self.project.workspace, project=self.project,
                                     name='Helper', provider='anthropic', model=agent.model)  # fmt: skip
        other = agents_inbox.post(
            source, agent=Agent.objects.get(pk=plain.pk), session=None, text='go'
        ).turn
        self.assertEqual(agents_box.spec(other.work)['app_env'], {})

    def test_a_cloud_project_builds_by_chat_in_the_sandbox(self):
        other = mkproject(owner=self.user, name='Cloud', github_repo='o/cloud')
        give_anthropic(other, validated=True)
        self.live(attach_box(other, agent_version='2.0.1'))
        answer = self.client.post(f'/api/devtools/streams/?project_id={other.id}',
                                  {'name': 'X'}, 'application/json')  # fmt: skip
        self.assertEqual(answer.status_code, 200, answer.content)
        build = answer.json()['build']
        agent = Agent.objects.get(pk=build['agent_id'])
        self.assertTrue(agent.sandbox)
        self.assertFalse(workstream_chat.local(workstream_chat.execution.of_agent(agent)))
        _, ship = self.urls(build)
        RunSession.objects.filter(project=other).update(build_changes={'files': []})
        refused = self.client.post(ship)
        self.assertEqual(refused.status_code, 409)
        self.assertIn('GitHub', refused.json()['detail'])
        self.token = 'ghs_x'
        self.assertEqual(self.client.post(ship).status_code, 202)
        job = self.job()
        self.assertEqual((job.params['workstream']['repo'], job.params['workstream']['local']),
                         ('o/cloud', False))  # fmt: skip
        self.assertNotIn('app_env', agents_box.spec(job))
        spec = agents_box.spec(job)
        self.assertEqual((spec['agent'], spec['push_token'], spec['folder']),
                         ({'sandbox': True}, 'ghs_x', ''))  # fmt: skip
        self.assertNotIn('ghs_x', repr(job.params))

    def test_a_worker_too_old_to_save_steps_is_told_to_update(self):
        other = mkproject(owner=self.user, name='Old', github_repo='o/old')
        attach_box(other, agent_version='2.0.0')
        answer = self.client.post(f'/api/devtools/streams/?project_id={other.id}',
                                  {'name': 'X'}, 'application/json')  # fmt: skip
        self.assertEqual(answer.status_code, 409)
        self.assertEqual(answer.json()['detail'], workstream_chat.OLD_BOX)
        self.assertFalse(RunSession.objects.filter(project=other).exists())

    def test_a_step_and_all_the_changes_are_read_with_no_git_at_all(self):
        build = self.create().json()['build']
        changes, _ = self.urls(build)
        self.assertEqual(self.client.get(changes).status_code, 409)
        first = self.step(build, 'a\nb\n', 'add b')
        second = self.step(build, 'a\nb\nc\n', 'add c')
        turns = f'/api/agents/turns/{second.id}'
        with (
            mock.patch.object(worktree_git, 'git', side_effect=AssertionError('git ran')),
            mock.patch('subprocess.run', side_effect=AssertionError('a process ran')),
        ):
            one = self.client.get(f'{turns}/changes/?path=a.txt').json()
            self.assertTrue('+c' in one['patch'] and not one['cut'])
            self.assertEqual(self.client.get(f'{turns}/changes/?path=zz').status_code, 404)
            whole = self.client.get(changes).json()
            patch = self.client.get(f'{changes}?path=a.txt').json()['patch']
            self.assertEqual(self.client.get(f'{changes}?path=zz').status_code, 404)
            listed = self.client.get(f'/api/agents/{build["agent_id"]}/turns/'
                                     f'?session={build["session"]}')  # fmt: skip
        self.assertEqual((whole['before'], whole['after']),
                         (first.checkpoint['before'], second.checkpoint['after']))  # fmt: skip
        self.assertEqual([f['path'] for f in whole['files']], ['a.txt'])
        self.assertEqual((whole['additions'], whole['deletions']), (2, 0))
        self.assertNotIn('patch', whole)
        self.assertNotIn('patch', whole['files'][0])
        self.assertTrue('+b' in patch and '+c' in patch)
        self.assertEqual(listed.json()[0]['checkpoint']['files'],
                         [{'path': 'a.txt', 'binary': False, 'additions': 1, 'deletions': 0,
                           'cut': False}])  # fmt: skip

    def test_a_patch_too_large_to_keep_says_so(self):
        build = self.create().json()['build']
        with mock.patch.object(worktree_git, 'FILE_CAP', 10):
            turn = self.step(build, 'a\nb\n', 'add b')
        got = self.client.get(f'/api/agents/turns/{turn.id}/changes/?path=a.txt').json()
        self.assertEqual(got, {'patch': '', 'cut': True})
        changes, _ = self.urls(build)
        self.assertEqual(self.client.get(f'{changes}?path=a.txt').json()['cut'], True)

    def test_revert_is_a_job_for_the_box_and_its_result_is_a_new_step(self):
        stream = self.create().json()
        build = stream['build']
        changes, ship = self.urls(build)
        first = self.step(build, 'a\nb\n', 'add b')
        second = self.step(build, 'a\nb\nc\n', 'add c')
        revert = f'/api/agents/turns/{second.id}/revert/'
        RunSession.objects.filter(pk=stream['id']).update(build_error='old')

        asked = self.client.post(revert)
        self.assertEqual((asked.status_code, asked.json()), (202, {'queued': True}))
        self.assertEqual((self.mine(stream)['busy'], self.mine(stream)['error']), ('revert', ''))
        for url in (revert, f'/api/agents/turns/{first.id}/revert/', ship):
            busy = self.client.post(url)
            self.assertEqual((busy.status_code, busy.json()['detail']),
                             (409, workstream_chat.BUSY['revert']))  # fmt: skip
        self.assertEqual(agents_box.login_refusal(self.job()), '')
        spec = agents_box.spec(self.job())
        self.assertEqual((spec['workstream']['op'], spec['agent'], spec['folder']),
                         ('revert', {'sandbox': False}, str(self.repo)))  # fmt: skip

        self.settle()
        self.assertEqual(self.mine(stream)['busy'], None)
        undo = AgentTurn.objects.get(source='revert')
        self.assertEqual((undo.checkpoint['reverts'], undo.status, undo.sent_by),
                         (second.id, 'done', self.user))  # fmt: skip
        second.refresh_from_db()
        self.assertEqual(second.checkpoint['reverted_by'], undo.id)
        after = self.client.get(f'{changes}?path=a.txt').json()
        self.assertEqual(after['additions'], 1)
        self.assertNotIn('+c', after['patch'])
        self.assertEqual(self.client.post(revert).status_code, 409)
        self.assertEqual(self.client.post(f'/api/agents/turns/{undo.id}/revert/').status_code, 409)

        nxt = AgentTurn.objects.create(agent_id=build['agent_id'], session=build['session'],
                                       prompt='next')  # fmt: skip
        self.assertIn('add c', workstream_chat.undone_note(nxt))

    def test_a_revert_that_cannot_be_done_leaves_why_until_the_next_one_starts(self):
        stream = self.create().json()
        build = stream['build']
        first = self.step(build, 'a\nb\n', 'add b')
        second = self.step(build, 'a\nB\n', 'change b')
        self.client.post(f'/api/agents/turns/{first.id}/revert/')
        self.settle()
        self.assertEqual((self.mine(stream)['busy'], self.mine(stream)['error']),
                         (None, 'Later steps changed the same lines. Revert those steps first.'))  # fmt: skip
        self.assertFalse(AgentTurn.objects.filter(source='revert').exists())

        self.client.post(f'/api/agents/turns/{second.id}/revert/')
        self.assertEqual(self.mine(stream)['error'], '')
        self.settle(ok=False, error='the sandbox is not ready')
        self.assertEqual(self.mine(stream)['error'],
                         'Could not revert the step. the sandbox is not ready')  # fmt: skip

        self.client.post(f'/api/agents/turns/{second.id}/revert/')
        agents_box.on_lost(self.job())
        got = self.mine(stream)
        self.assertEqual((got['busy'], got['error']),
                         (None, f'Could not revert the step. {workstream_chat.BOX_LOST}'))  # fmt: skip

    def test_nothing_is_reverted_or_shipped_while_the_chat_is_answering_or_the_box_is_away(self):
        build = self.create().json()['build']
        turn = self.step(build, 'a\nb\n', 'add b')
        _, ship = self.urls(build)
        running = AgentTurn.objects.create(agent_id=build['agent_id'], session=build['session'],
                                           prompt='more', status='running')  # fmt: skip
        for url in (f'/api/agents/turns/{turn.id}/revert/', ship):
            answer = self.client.post(url)
            self.assertEqual((answer.status_code, answer.json()['detail']),
                             (409, workstream_chat.RUNNING))  # fmt: skip
        running.delete()
        WorkerHost.objects.filter(pk=self.project.box_id).update(last_seen_at=None)
        self.assertEqual(self.client.post(ship).status_code, 409)
        self.assertFalse(HostWork.objects.filter(params__has_key='workstream').exists())

    def test_with_github_ship_pushes_and_opens_one_pull_request_and_reuses_it(self):
        self.project.github_repo = 'o/r'
        self.project.save(update_fields=['github_repo'])
        self.token = 'ghp_tok'
        stream = self.create(target_branch='main').json()
        build = stream['build']
        self.assertEqual(build['ships'], 'pr')
        _, ship = self.urls(build)
        self.assertEqual(self.client.post(ship).status_code, 409)
        first = self.step(build, 'a\nb\n', 'add b\nand more')
        self.step(build, 'a\nb\nc\n', 'add c')

        self.assertEqual(self.client.post(ship).json(), {'queued': True})
        self.assertEqual(self.mine(stream)['busy'], 'ship')
        job = self.job()
        self.assertEqual(job.params['workstream'], {
            'op': 'ship', 'branch': stream['base_branch'], 'repo': 'o/r', 'local': True,
            'stream_id': stream['id'], 'session': build['session']})  # fmt: skip
        self.assertEqual(agents_box.spec(job)['push_token'], 'ghp_tok')
        self.assertNotIn('ghp_tok', repr(job.params))
        made = _Resp(201, {'html_url': PR})
        with (
            mock.patch.object(agents_issues.requests, 'get', return_value=_Resp(200, [])) as get,
            mock.patch.object(agents_issues.requests, 'post', return_value=made) as post,
            mock.patch.object(trackers, 'after_pr') as said,
        ):
            self.settle({'shipped': {'sha': first.checkpoint['after'], 'pushed': True}})
        said.assert_called_once_with(stream['id'], PR)
        self.assertEqual(get.call_args.kwargs['params'],
                         {'head': f'o:{stream["base_branch"]}', 'state': 'open'})  # fmt: skip
        self.assertEqual(post.call_args.kwargs['json'], {
            'title': 'feat: Dark mode', 'head': stream['base_branch'], 'base': 'main',
            'body': '- add b\n- add c'})  # fmt: skip
        got = self.mine(stream)
        self.assertEqual((got['shipped']['sha'], got['shipped']['pr_url'], got['busy'], got['error']),
                         (first.checkpoint['after'], PR, None, ''))  # fmt: skip

        self.client.post(ship)
        with (
            mock.patch.object(agents_issues.requests, 'get',
                              return_value=_Resp(200, [{'html_url': PR, 'url': API, 'body': '- add b'}])),
            mock.patch.object(agents_issues.requests, 'post') as post,
            mock.patch.object(agents_issues.requests, 'patch') as patch,
        ):  # fmt: skip
            self.settle({'shipped': {'sha': 'b' * 40, 'pushed': True}})
        post.assert_not_called()
        self.assertEqual((patch.call_args.args[0], patch.call_args.kwargs['json']),
                         (API, {'body': '- add b\n- add c'}))  # fmt: skip
        got = self.mine(stream)['shipped']
        self.assertEqual((got['sha'], got['pr_url']), ('b' * 40, PR))

        self.client.post(ship)
        with mock.patch.object(agents_issues.requests, 'get', return_value=_Resp(200, [])):
            self.settle({'shipped': {'sha': 'b' * 40, 'pushed': False}})
        self.assertEqual(self.mine(stream)['shipped']['at'], got['at'])

    def test_a_pull_request_github_refuses_is_said_and_the_push_stands(self):
        self.project.github_repo = 'o/r'
        self.project.save(update_fields=['github_repo'])
        self.token = 'ghp_tok'
        stream = self.create(target_branch='main').json()
        self.step(stream['build'], 'a\nb\n', 'add b')
        self.client.post(self.urls(stream['build'])[1])
        no = _Resp(422, {'message': 'Validation Failed'})
        with (
            mock.patch.object(agents_issues.requests, 'get', return_value=_Resp(200, [])),
            mock.patch.object(agents_issues.requests, 'post', return_value=no),
        ):
            self.settle({'shipped': {'sha': 'c' * 40, 'pushed': True}})
        got = self.mine(stream)
        self.assertEqual((got['shipped']['sha'], got['shipped']['pr_url']), ('c' * 40, ''))
        self.assertIn('GitHub did not open the pull request (422)', got['error'])

    def test_with_no_github_ship_moves_the_branch_in_the_folder(self):
        stream = self.create().json()
        build = stream['build']
        turn = self.step(build, 'a\nb\n', 'add b')
        self.client.post(self.urls(build)[1])
        job = self.job().params['workstream']
        self.assertEqual((job['repo'], job['local'], job['branch']),
                         ('', True, stream['base_branch']))  # fmt: skip
        self.assertNotIn('push_token', agents_box.spec(self.job()))
        with mock.patch.object(agents_issues.requests, 'get') as get:
            self.settle({'shipped': {'sha': turn.checkpoint['after'], 'pushed': False}})
        get.assert_not_called()
        got = self.mine(stream)
        self.assertEqual(got['shipped']['pr_url'], '')
        self.assertEqual(
            (got['shipped']['sha'], got['ships']), (turn.checkpoint['after'], 'branch')
        )

        self.client.post(self.urls(build)[1])
        self.settle({'error': 'x is checked out in the project folder. Switch away from it first.'})
        got = self.mine(stream)
        self.assertEqual(got['shipped']['sha'], turn.checkpoint['after'])
        self.assertIn('checked out', got['error'])

    def test_its_chat_is_reviewed_for_memory_when_it_ships_and_not_as_it_goes(self):
        build = self.create().json()['build']
        agent = Agent.objects.get(pk=build['agent_id'])
        self.assertIn('type check', agent.instructions)
        busy = AgentTurn.objects.create(agent=agent, session=build['session'], prompt='work',
                                        status='running')  # fmt: skip
        for seq in range(agents_review.REVIEW_STEPS + 1):
            busy.steps.create(seq=seq, kind='tool_call', name='bash', payload={'id': str(seq)})
        with self.captureOnCommitCallbacks(execute=True):
            agents.settle(busy, 'done', 'worked')
        reviews = AgentTurn.objects.filter(source=agents_review.SOURCE)
        self.assertFalse(reviews.exists())

        turn = self.step(build, 'a\nb\n', 'add b')
        for _ in range(2):  # a second Ship with nothing new is not reviewed again
            self.client.post(self.urls(build)[1])
            self.settle({'shipped': {'sha': turn.checkpoint['after'], 'pushed': False}})
        self.assertIn('Message: add b', reviews.get().prompt)
        self.assertIn('Message: work', reviews.get().prompt)

    def test_the_builder_of_a_project_keeps_up_with_its_instructions(self):
        build = self.create().json()['build']
        Agent.objects.filter(pk=build['agent_id']).update(instructions='old')
        self.create()
        self.assertEqual(Agent.objects.get(pk=build['agent_id']).instructions,
                         workstream_chat.INSTRUCTIONS)  # fmt: skip
