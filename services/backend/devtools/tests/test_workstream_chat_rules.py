"""A chat-built workstream under the workspace's rules: the ticket its names must carry, when it
takes a message, and how each chat asks before risky steps.

infra/scripts/backend_tests_sqlite.sh devtools.tests.test_workstream_chat_rules
"""

from unittest import mock

from .. import (
    agents_box,
    agents_inbox,
    agents_issues,
    workstream_chat,
)
from ..models import Agent, AgentTurn, RunSession
from .workstream_chat_case import API, PR, ChatCase, _Resp


class ChatWorkstreamRules(ChatCase):
    def test_a_workspace_that_requires_a_ticket_refuses_a_workstream_with_none(self):
        self.rule()
        refused = self.create()
        self.assertEqual(refused.status_code, 400)
        self.assertIn('requires a ticket', refused.json()['detail'])
        self.assertFalse(RunSession.objects.filter(project=self.project, name='Dark mode').exists())
        made = self.create(issue_key='KAN-7').json()
        self.assertIn('KAN-7', made['base_branch'])
        self.assertEqual(made['build']['held'], '')

    def test_a_ticket_unlinked_later_holds_the_chat_and_ship_and_says_why(self):
        stream = self.create().json()
        build = stream['build']
        self.step(build, 'a\nb\n', 'add b')
        self.rule()
        held = self.mine(stream)['held']
        self.assertIn('Link a ticket to this workstream.', held)
        agent = Agent.objects.get(pk=build['agent_id'])
        with self.assertRaisesMessage(ValueError, 'Link a ticket'):
            agents_inbox.post(agents_inbox.Source.APP, agent=agent, session=build['session'], text='go')  # fmt: skip
        shipped = self.client.post(self.urls(build)[1])
        self.assertEqual((shipped.status_code, shipped.json()['detail']), (409, held))

    def test_the_ticket_is_in_each_steps_commit_the_revert_and_the_pull_requests_title(self):
        self.rule(pr_title_template='{ticket} {title}')
        self.project.github_repo = 'o/r'
        self.project.save(update_fields=['github_repo'])
        self.token = 'ghp_tok'
        stream = self.create(target_branch='main', issue_key='KAN-7').json()
        build = stream['build']
        agent = Agent.objects.get(pk=build['agent_id'])
        turn = agents_inbox.post(agents_inbox.Source.APP, agent=agent, session=build['session'],
                                 text='add  b\nplease').turn  # fmt: skip
        self.assertEqual(workstream_chat.step_message(turn), 'KAN-7: add b please')
        AgentTurn.objects.filter(pk=turn.pk).update(status='done')
        first = self.step(build, 'a\nb\n', 'add b')
        self.client.post(f'/api/agents/turns/{first.id}/revert/')
        self.assertEqual(self.settle()['message'], 'KAN-7: Revert: add b')
        self.step(build, 'a\nc\n', 'add c')
        self.client.post(self.urls(build)[1])
        with (
            mock.patch.object(agents_issues.requests, 'get', return_value=_Resp(200, [])),
            mock.patch.object(agents_issues.requests, 'post', return_value=_Resp(201, {'html_url': PR})) as post,
        ):  # fmt: skip
            self.settle({'shipped': {'sha': 'c' * 40, 'pushed': True}})
        sent = post.call_args.kwargs['json']
        self.assertEqual(sent['title'], 'KAN-7 Dark mode')
        self.assertEqual(sent['body'], '- add c\n\nImplements KAN-7')

    def test_shipping_again_keeps_the_ticket_in_the_open_pull_requests_description(self):
        self.project.github_repo = 'o/r'
        self.project.save(update_fields=['github_repo'])
        self.token = 'ghp_tok'
        build = self.create(target_branch='main', issue_key='KAN-7').json()['build']
        self.step(build, 'a\nb\n', 'add b')
        self.client.post(self.urls(build)[1])
        there = {'url': API, 'html_url': PR, 'body': '- an older step'}
        with (
            mock.patch.object(agents_issues.requests, 'get', return_value=_Resp(200, [there])),
            mock.patch.object(agents_issues.requests, 'patch') as patch,
        ):  # fmt: skip
            self.settle({'shipped': {'sha': 'c' * 40, 'pushed': True}})
        self.assertEqual(patch.call_args.kwargs['json'], {'body': '- add b\n\nImplements KAN-7'})

    def test_a_message_waits_for_a_model_to_be_picked_and_for_a_revert_or_ship_to_end(self):
        build = self.create(picked='').json()['build']
        agent = Agent.objects.get(pk=build['agent_id'])
        say = lambda: agents_inbox.post(agents_inbox.Source.APP, agent=agent, session=build['session'], text='go')  # noqa: E731  # fmt: skip
        with self.assertRaisesMessage(ValueError, 'Choose a model first.'):
            say()
        Agent.objects.filter(pk=agent.pk).update(provider='anthropic', model='claude-sonnet-5-5')
        agent.refresh_from_db()
        first = self.step(build, 'a\nb\n', 'add b')
        self.client.post(f'/api/agents/turns/{first.id}/revert/')
        with self.assertRaisesMessage(ValueError, 'A step is being reverted.'):
            say()
        self.settle()
        self.assertTrue(say().turn)

    def test_a_chat_keeps_how_it_asks_and_a_new_one_starts_with_the_last_choice(self):
        old, new = self.create().json(), self.create(name='Next').json()
        agent = Agent.objects.get(pk=old['build']['agent_id'])
        say = lambda s, **run: agents_inbox.post(agents_inbox.Source.APP, agent=agent, session=s['build']['session'], text='go', **run).turn  # noqa: E731  # fmt: skip
        mode = lambda s: self.mine(s)['approvals']  # noqa: E731
        self.assertEqual((mode(old), say(old).settings['approvals']), ('ask', 'ask'))
        AgentTurn.objects.update(status='done')
        # the person switches the other chat to Allow all: kept for it before any message
        set_ = lambda s, value: self.client.patch(f'/api/devtools/streams/{s["id"]}/?project_id={self.project.id}', {'approvals': value}, 'application/json')  # noqa: E731  # fmt: skip
        self.assertEqual(set_(new, 'all').json()['build']['approvals'], 'all')
        self.assertEqual((mode(new), mode(old)), ('all', 'ask'))
        self.assertEqual(agents_box._fields(say(new))['approvals'], 'all')
        AgentTurn.objects.update(status='done')
        self.assertEqual(say(old).settings['approvals'], 'ask')
        # a new workstream starts with that last choice, and keeps it when another chat changes
        fresh = self.create(name='Fresh').json()
        self.assertEqual(fresh['build']['approvals'], 'all')
        set_(old, 'auto')
        AgentTurn.objects.update(status='done')
        self.assertEqual(say(fresh).settings['approvals'], 'all')
        self.assertEqual(set_(old, 'never').status_code, 400)
        self.assertEqual(mode(old), 'auto')

    def test_the_builder_takes_a_model_pick_and_nothing_else_and_only_in_a_workstream(self):
        made = self.create().json()['build']
        agent = Agent.objects.get(pk=made['agent_id'])
        url = f'/api/agents/{agent.id}/'
        loose = {'worktree': False, 'rules': [{'pattern': 'shell', 'action': 'allow'}]}
        self.assertEqual(self.client.patch(url, loose, 'application/json').status_code, 400)
        self.assertEqual(self.client.delete(url).status_code, 400)
        self.assertEqual(self.client.patch(url, {'model': 'claude-opus-5-5'}, 'application/json').status_code, 200)  # fmt: skip
        agent.refresh_from_db()
        self.assertEqual((agent.worktree, agent.rules, agent.model), (True, [], 'claude-opus-5-5'))
        with self.assertRaisesMessage(ValueError, 'Open a workstream'):
            agents_inbox.post(agents_inbox.Source.APP, agent=agent, session=None, text='go')
