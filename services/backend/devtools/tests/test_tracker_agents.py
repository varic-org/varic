"""Issue keys, phase 4: keys written in a workstream's chat, a Slack thread that asks which key,
the Create-issue workflow node, a recurring finding commented on Varic's own issue, and the
workspace switch that lets agents create issues. Never a search, never a status change.
"""

from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase, tag

from agentbuilder.integrations import REGISTRY, BlastRadius, Tier
from agentbuilder.models import NodeRun, WorkflowDefinition, WorkflowRun
from agentbuilder.run_builder import run_definition
from agentbuilder.slack import APPROVE_ACTION, APPROVE_ISSUE_ACTION, approval_blocks
from agentbuilder.slack_issue import pick_issue, thread_issue
from integrations.tracker import TrackerError, tracker_for
from integrations.tracker._fakes import jira_server

from .. import issue_keys, tracker_agents, trackers
from ..factories import mkproject
from ..models import (
    DevToolsConversation,
    DevToolsMessage,
    DevToolsTicket,
    IssueFingerprint,
    IssueLink,
    RunSession,
)

JIRA = tracker_for('jira')


@tag('desktop')
class Case(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ta_user', 'ta@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.ws = self.project.workspace
        self.client.force_login(self.user)
        self.server = jira_server()
        for target, fake in (
            ('available', lambda ws, project=None: [JIRA]),
            ('_credentials', lambda t, project, workspace=None: {}),
            ('_with', lambda t, creds, scope, fn, timeout=None: fn(self.server)),
        ):
            p = mock.patch.object(trackers, target, fake)
            p.start()
            self.addCleanup(p.stop)
        self.ws.issue_tracker, self.ws.issue_tracker_scope = 'jira', 'UF'
        self.ws.branch_template = '{type}/{ticket}-{slug}'
        self.ws.save()

    def tools(self):
        return [name for name, _ in self.server.calls]


class KeysInText(TestCase):
    def test_keys_are_read_off_prose_and_nothing_else(self):
        self.assertEqual(
            issue_keys.keys_in(
                'fix UF-1394 and ENG-2, not utf-8 or GPT-4o', 'again UF-1394, see (GH-12).'
            ),
            ['UF-1394', 'ENG-2', 'GH-12'],
        )


class AgentsCreateIssues(Case):
    def test_tracker_create_and_comment_are_the_only_act_capabilities(self):
        acts = [(m.id, a.id) for m in REGISTRY.all() for a in m.actions if a.tier == Tier.ACT]
        self.assertEqual(acts, [('tracker', 'create_issue'), ('tracker', 'comment_issue')])
        self.assertTrue(
            all(a.blast_radius == BlastRadius.REVERSIBLE for a in REGISTRY.get('tracker').actions)
        )

    def test_the_workspace_can_turn_it_off(self):
        self.assertEqual(tracker_agents.refusal(self.project), '')
        r = self.client.put(f'/api/devtools/workspaces/{self.ws.id}/naming/', content_type='application/json',
                            data={'issue_tracker': 'jira', 'issue_tracker_scope': 'UF', 'agents_create_issues': False})  # fmt: skip
        self.assertFalse(r.json()['agents_create_issues'])
        self.project.refresh_from_db()
        self.assertIn('may not create tickets', tracker_agents.refusal(self.project))

    def test_a_recurring_finding_is_commented_on_varics_issue_never_a_second_one(self):
        first = tracker_agents.file(self.project, 'Login 500s', 'trace 1', fingerprint='login-500')
        again = tracker_agents.file(self.project, 'Login 500s', 'trace 2', fingerprint='login-500')
        self.assertEqual((first['key'], first['created']), ('UF-77', True))
        self.assertEqual((again['key'], again['created']), ('UF-77', False))
        self.assertEqual(self.tools().count('createJiraIssue'), 1)
        comment = dict(self.server.calls)['addOrEditJiraIssueComment']
        self.assertEqual(
            (comment['issueIdOrKey'], comment['commentBody']), ('UF-77', 'Seen again:\n\ntrace 2')
        )
        self.assertEqual(IssueFingerprint.objects.get(fingerprint='login-500').seen, 2)
        self.assertNotIn('transitionJiraIssue', self.tools())

    def test_a_finding_is_claimed_per_tracker_before_its_issue_is_filed(self):
        IssueFingerprint.objects.create(
            workspace=self.ws, tracker='linear', fingerprint='login-500', key='ENG-1'
        )
        self.assertTrue(
            tracker_agents.file(self.project, 'L', 'b', fingerprint='login-500')['created']
        )
        IssueFingerprint.objects.filter(tracker='jira').update(key='')  # another run filing it
        with self.assertRaisesMessage(TrackerError, 'being created right now'):
            tracker_agents.file(self.project, 'L', 'b', fingerprint='login-500')
        self.assertEqual(self.tools().count('createJiraIssue'), 1)

    def test_a_failed_filing_releases_its_claim(self):
        self.server = jira_server(createJiraIssue=((), RuntimeError('no permission')))
        with self.assertRaises(TrackerError):
            tracker_agents.file(self.project, 'L', 'b', fingerprint='login-500')
        self.assertFalse(IssueFingerprint.objects.exists())


class CreateIssueNode(Case):
    def run_graph(self, nodes, edges, payload=None):
        d = WorkflowDefinition.objects.create(owner=self.user, project=self.project, name='wf',
                                              nodes=nodes, edges=edges)  # fmt: skip
        return run_definition(d, owner=self.user, project=self.project, trigger_payload=payload)

    def test_the_node_files_an_issue_and_the_coding_run_carries_its_key(self):
        run = self.run_graph(
            [{'id': 'start', 'type': 'trigger', 'config': {}},
             {'id': 'file', 'type': 'create_issue', 'config': {'cfg': {'title': 'Login 500s', 'body': 'trace', 'fingerprint': 'f1'}}},
             {'id': 'fix', 'type': 'launch_run', 'config': {'cfg': {'objective': 'Fix login', 'issue_key': '{{ file.key }}'}}}],
            [{'source': 'start', 'target': 'file'}, {'source': 'file', 'target': 'fix'}],
        )  # fmt: skip
        out = NodeRun.objects.get(run=run, node_id='file').outputs
        self.assertEqual((out['key'], out['created']), ('UF-77', True))
        session = DevToolsTicket.objects.get(id=f'WF-{run.id}-1').stream
        self.assertEqual(session.base_branch, 'fix/UF-77-fix-login')
        self.assertEqual(issue_keys.key_of(session), 'UF-77')

    def test_the_node_files_in_the_detected_tracker_with_nothing_chosen(self):
        self.ws.issue_tracker, self.ws.issue_tracker_scope = '', ''
        self.ws.save()
        run = self.run_graph(
            [{'id': 'start', 'type': 'trigger', 'config': {}},
             {'id': 'file', 'type': 'create_issue', 'config': {'cfg': {'title': 'Login 500s'}}}],
            [{'source': 'start', 'target': 'file'}],
        )  # fmt: skip
        self.assertEqual(NodeRun.objects.get(run=run, node_id='file').outputs['key'], 'UF-77')
        self.assertEqual(dict(self.server.calls)['createJiraIssue']['projectKey'], 'UF')
        self.ws.refresh_from_db()
        self.assertEqual((self.ws.issue_tracker, self.ws.issue_tracker_scope), ('jira', 'UF'))

    def test_switched_off_the_node_fails_by_name(self):
        self.ws.agents_create_issues = False
        self.ws.save()
        run = self.run_graph(
            [{'id': 'start', 'type': 'trigger', 'config': {}},
             {'id': 'file', 'type': 'create_issue', 'config': {'cfg': {'title': 'x'}}}],
            [{'source': 'start', 'target': 'file'}],
        )  # fmt: skip
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('may not create tickets', NodeRun.objects.get(run=run, node_id='file').error)
        self.assertEqual(self.server.calls, [])

    def test_a_slack_thread_that_wrote_no_key_gets_a_new_issue_when_allowed(self):
        run = self.run_graph(
            [{'id': 'start', 'type': 'trigger', 'config': {}},
             {'id': 'fix', 'type': 'launch_run', 'config': {'cfg': {'objective': 'Fix login'}}}],
            [{'source': 'start', 'target': 'fix'}], payload={'create_issue': True},
        )  # fmt: skip
        link = IssueLink.objects.get(session=DevToolsTicket.objects.get(id=f'WF-{run.id}-1').stream)
        self.assertEqual((link.key, link.created_by_varic), ('UF-77', True))


class SlackAsksWhichKey(Case):
    def test_one_key_is_used_several_are_asked_none_creates(self):
        thread = [{'text': 'Checkout breaks UF-1', 'bot': False}, {'text': 'see UF-9', 'bot': True}]
        self.assertEqual(
            thread_issue('<@U1> fix it', thread), {'issue_keys': ['UF-1'], 'issue_key': 'UF-1'}
        )
        two = thread_issue('<@U1> also UF-2', thread)
        self.assertEqual(two, {'issue_keys': ['UF-1', 'UF-2'], 'create_issue': False})
        self.assertEqual(thread_issue('<@U1> fix it', []), {'issue_keys': [], 'create_issue': True})

    def test_the_approval_message_has_a_button_per_key_and_a_new_one(self):
        blocks = approval_blocks('Fix it', 7, ['UF-1', 'UF-2'], can_create=True)
        self.assertEqual(blocks[1]['elements'][0]['text'], 'Which ticket is this for?')
        buttons = blocks[-1]['elements']
        self.assertEqual(
            [b['text']['text'] for b in buttons],
            ['Run on UF-1', 'Run on UF-2', 'Create a new ticket', 'Reject'],
        )
        self.assertEqual([b['value'] for b in buttons[:3]], ['7|UF-1', '7|UF-2', '7|+'])
        self.assertEqual(len({b['action_id'] for b in buttons}), 4)
        self.assertTrue(buttons[0]['action_id'].startswith(APPROVE_ISSUE_ACTION))
        single = approval_blocks('Fix it', 7, ['UF-1'])[1]['elements']
        self.assertEqual(single[0]['action_id'], APPROVE_ACTION)

    def test_the_choice_flows_into_the_run_only_when_the_thread_named_it(self):
        d = WorkflowDefinition.objects.create(
            owner=self.user, project=self.project, name='wf', nodes=[], edges=[]
        )
        run = WorkflowRun.objects.create(definition=d, owner=self.user, project=self.project,
                                         trigger_payload={'issue_keys': ['UF-1', 'UF-2']})  # fmt: skip
        self.assertFalse(pick_issue(run, 'UF-3'))
        self.assertTrue(pick_issue(run, 'UF-2'))
        self.assertEqual(run.trigger_payload['issue_key'], 'UF-2')
        self.assertTrue(pick_issue(run, '+'))
        self.assertEqual(
            (run.trigger_payload['issue_key'], run.trigger_payload['create_issue']), ('', True)
        )

    def test_a_key_button_is_queued_as_an_approval_with_its_choice(self):
        from agentbuilder.slack_ingest import ingest_interaction

        with mock.patch('core.background.submit') as submit:
            ingest_interaction({'type': 'block_actions', 'actions': [
                {'action_id': f'{APPROVE_ISSUE_ACTION}_1', 'value': '7|UF-2'}], 'user': {'id': 'U1'}})  # fmt: skip
        args = submit.call_args.args
        self.assertEqual((args[1], args[2], args[-1]), (7, True, 'UF-2'))


class WorkstreamChat(Case):
    def setUp(self):
        super().setUp()
        self.stream = RunSession.objects.create(
            owner=self.user, project=self.project, name='S', auto_close=False
        )
        self.conv = DevToolsConversation.objects.create(
            project=self.project, owner=self.user, stream=self.stream
        )
        DevToolsMessage.objects.create(
            conversation=self.conv, role='user', content='fix UF-1394 please'
        )
        DevToolsMessage.objects.create(
            conversation=self.conv, role='assistant', content='and ENG-1?'
        )

    def test_a_key_the_user_wrote_rides_the_draft_and_offers_the_link(self):
        keys = issue_keys.chat_keys(self.conv)
        self.assertEqual(keys, ['UF-1394'])
        self.assertEqual(
            issue_keys.draft_issue(self.conv, keys, 'Fix the login'),
            {'issue_key': 'UF-1394', 'issue_offer': True},
        )

    def test_general_chat_has_no_issue_features(self):
        general = DevToolsConversation.objects.create(project=self.project, owner=self.user)
        DevToolsMessage.objects.create(conversation=general, role='user', content='fix UF-1394')
        self.assertEqual(issue_keys.chat_keys(general), [])
        r = self.client.post(f'/api/devtools/chat/{general.id}/link-issue/?project_id={self.project.id}',
                             data={'issue_key': 'UF-1394'}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 400)

    def test_one_click_links_it_to_the_workstream(self):
        r = self.client.post(f'/api/devtools/chat/{self.conv.id}/link-issue/?project_id={self.project.id}',
                             data={'issue_key': 'UF-1394'}, content_type='application/json')  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['issue']['title'], 'Title of UF-1394')
        self.assertEqual(
            issue_keys.draft_issue(self.conv, ['UF-1394'], ''),
            {'issue_key': 'UF-1394', 'issue_offer': False},
        )

    def test_with_an_issue_already_linked_the_key_relates(self):
        issue_keys.link(self.stream, 'UF-1')
        issue_keys.relate(self.stream, 'UF-1394')
        issue_keys.relate(self.stream, 'UF-1')
        roles = sorted((lk.role, lk.key) for lk in self.stream.issue_links.all())
        self.assertEqual(roles, [('implements', 'UF-1'), ('relates', 'UF-1394')])
