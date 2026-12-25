"""What a build tells its agent about each mark, and what a build comes to afterwards."""

import json
from unittest import mock

from django.test import SimpleTestCase, tag

from devtools import agents_chats, agents_issues, agents_tools, branch_naming, tracker_agents
from devtools.connection_scope import SYSTEM
from devtools.extension import agent as extension_agent
from devtools.extension import marks as extension_marks
from devtools.models import AgentTurn, ExtensionBuild, ExtensionVerdict, Workspace
from integrations.tracker import TrackerError

from .extension_builder_case import picked
from .test_extension_agent import PR, BuildCase
from .test_extension_arc import entry, packet

Decision = ExtensionVerdict.Decision
Status = ExtensionBuild.Status
SIDE = {'kind': 'style', 'property': 'margin', 'side': 'top', 'from': '80px', 'to': '60px',
        'delta': -20,
        'declarations': [{'property': 'margin', 'side': 'top', 'from': '80px', 'to': '60px'}]}  # fmt: skip


def scoped(applies_to, count=3):
    return {**SIDE, 'scope': {'applies_to': applies_to, 'sibling_count': count, 'sibling_index': 2,
                              'asked_at_pick_time': True}}  # fmt: skip


@tag('desktop')
class MessageTests(BuildCase):
    def message(self, *entries):
        picked(self.project, self.user)
        body = packet(list(entries), [t for e in entries for t in e['targets']])
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.post(body).status_code, 202)
        return ExtensionBuild.objects.get().agent_turn.prompt

    def test_a_change_to_one_side_names_the_side(self):
        text = self.message(entry('e_1', ['t_1'], intent=SIDE))
        self.assertIn('margin (top side only): 80px → 60px', text)

    def test_a_mark_says_whether_it_is_this_element_or_all_like_it(self):
        text = self.message(
            entry('e_1', ['t_1'], intent=scoped('one')), entry('e_2', ['t_2'], intent=scoped('all'))
        )
        self.assertIn('Applies to: only this element, not the other 2 like it.', text)
        self.assertIn('Applies to: all 3 matching elements.', text)
        self.assertIn('When a mark says what it applies to, follow it', text)

    def test_an_only_child_says_nothing_about_scope(self):
        self.assertNotIn(
            'Applies to:', self.message(entry('e_1', ['t_1'], intent=scoped('one', 1)))
        )

    def test_a_note_is_told_apart_from_a_change(self):
        note = entry('e_1', ['t_1'], mode='region', note='Footer is fine.',
                     intent={'kind': 'region', 'disposition': 'note'})  # fmt: skip
        text = self.message(note)
        self.assertIn('This mark is a note only: make no code change for it.', text)
        self.assertIn('Notes from the designer', text)

    def test_nobody_is_there_to_answer_a_question(self):
        self.assertIn('never stop to ask a question', self.message(entry('e_1', ['t_1'])))


@tag('desktop')
class NoteTests(BuildCase):
    def body(self, n=2):
        note = entry('e_1', ['t_1'], mode='region', note='Footer is fine.',
                     intent={'kind': 'region', 'disposition': 'note'})  # fmt: skip
        return packet([note, entry('e_2', ['t_2'])], ['t_1', 't_2'])

    def test_a_note_reported_as_noted_is_no_warning_in_the_panel(self):
        build, turn = self.started()
        note, change = self.keys(build)
        agents_tools.runner('report_results')(turn, 'report_results', {'results': json.dumps([
            {'key': note, 'outcome': 'noted'}, {'key': change, 'outcome': 'could_not_place',
                                                'reason': 'no such element'}])})  # fmt: skip
        marks = {m['key']: m for m in self.poll(build)['marks']}
        self.assertEqual(marks[note]['outcome'], 'noted')
        self.assertEqual(marks[note]['reason'], extension_agent.NOTED_REASON)
        self.assertEqual(marks[change]['outcome'], 'could_not_place')
        self.assertEqual(self.end(turn).status, Status.DONE)

    def test_a_change_cannot_be_reported_as_noted(self):
        build, turn = self.started()
        note, change = self.keys(build)
        with self.assertRaisesRegex(
            ValueError, f'{change}: outcome is placed or could_not_place\\.'
        ):
            extension_agent.tool(turn, 'report_results', {'results': [
                {'key': note, 'outcome': 'noted'}, {'key': change, 'outcome': 'noted'}]})  # fmt: skip
        self.assertTrue(ExtensionVerdict.objects.filter(decision=Decision.PENDING).exists())


@tag('desktop')
class TicketTests(BuildCase):
    def setUp(self):
        super().setUp()
        Workspace.objects.filter(pk=self.project.workspace_id).update(
            require_issue_key=True, issue_key_pattern=r'KAN-\d+',
            issue_key_required_in=['branch', 'pr_title'],
        )  # fmt: skip
        self.project.refresh_from_db()

    def test_the_build_is_given_its_ticket_before_it_runs(self):
        filed = {'key': 'KAN-7', 'url': 'https://t/KAN-7', 'created': True}
        with mock.patch.object(tracker_agents, 'refusal', return_value=''), \
                mock.patch.object(tracker_agents, 'file', return_value=filed) as file:  # fmt: skip
            build, turn = self.started()
        self.assertIn('Chrome extension build #', file.call_args.args[1])
        self.assertIn('Ticket for this build: KAN-7. Pass it as issue', turn.prompt)

    def test_a_workspace_whose_agents_may_not_create_tickets_refuses_the_build(self):
        picked(self.project, self.user)
        with mock.patch.object(tracker_agents, 'refusal', return_value=tracker_agents.OFF):
            resp = self.post()
        self.assertEqual(resp.status_code, 403)
        self.assertIn('could not create the ticket for this build', resp.json()['detail'])
        self.assertIn(tracker_agents.OFF, resp.json()['detail'])

    def test_a_tracker_that_fails_at_the_start_fails_the_build_with_the_reason(self):
        with mock.patch.object(tracker_agents, 'refusal', return_value=''), \
                mock.patch.object(tracker_agents, 'file', side_effect=TrackerError('Jira said no')):  # fmt: skip
            picked(self.project, self.user)
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.post().status_code, 202)
        build = ExtensionBuild.objects.get()
        self.assertEqual(build.status, Status.FAILED)
        self.assertIn('Jira said no.', build.failure_reason)
        self.assertIsNone(build.agent_turn)

    def test_no_ticket_is_made_where_none_is_asked_for(self):
        Workspace.objects.filter(pk=self.project.workspace_id).update(require_issue_key=False)
        with mock.patch.object(tracker_agents, 'file') as file:
            _build, turn = self.started()
        file.assert_not_called()
        self.assertNotIn('Ticket for this build', turn.prompt)


@tag('desktop')
class LatePullRequestTests(BuildCase):
    def test_a_pull_request_opened_later_from_the_chat_makes_the_build_done(self):
        build, turn = self.started()
        self.report(turn, build)
        self.assertEqual(self.end(turn).failure_reason, extension_agent.NO_PR)
        more = self.say(turn.agent, turn.session, 'open the pull request')
        extension_agent.pr_opened(more, PR)
        build.refresh_from_db()
        self.assertEqual((build.status, build.failure_reason, build.pr_url), (Status.DONE, '', PR))

    def test_a_build_that_failed_for_another_reason_stays_failed(self):
        build, turn = self.started()
        self.end(turn, AgentTurn.Status.CANCELLED)
        more = self.say(turn.agent, turn.session, 'open the pull request')
        extension_agent.pr_opened(more, PR)
        build.refresh_from_db()
        self.assertEqual((build.status, build.failure_reason),
                         (Status.FAILED, extension_agent.STOPPED))  # fmt: skip

    def test_a_failed_build_is_a_failed_run_in_activity(self):
        build, turn = self.started()
        self.report(turn, build)
        self.end(turn)
        body = self.client.get(
            f'/api/agents/{turn.agent_id}/usage/', {'days': 7, 'tz': 'UTC'}
        ).json()
        self.assertEqual((body['totals']['runs'], body['totals']['failed']), (1, 1))
        self.assertEqual(body['recent'][0]['status'], 'failed')
        self.assertEqual(
            body['recent'][0]['outcome'], f'Build failed: {extension_agent.NO_PR}'[:120]
        )

    def test_activity_reads_a_failed_build_as_usage_does_and_forgets_it_once_recovered(self):
        build, turn = self.started()
        self.report(turn, build)
        self.end(turn)
        url = f'/api/agents/{turn.agent_id}/turns/'
        why = f'Build failed: {extension_agent.NO_PR}'[:120]
        self.assertEqual(self.client.get(url).json()[0]['build_failed'], why)
        self.assertEqual(
            self.client.get(f'/api/agents/turns/{turn.pk}/').json()['build_failed'], why
        )
        extension_agent.pr_opened(self.say(turn.agent, turn.session, 'open it'), PR)
        self.assertFalse(any('build_failed' in t for t in self.client.get(url).json()))

    def test_a_failed_builds_chat_reads_failed_until_its_pull_request_opens(self):
        build, turn = self.started()
        self.assertEqual(agents_chats.sessions(turn.agent, actor=SYSTEM)[0]['build_failed'], '')
        self.report(turn, build)
        self.end(turn)
        why = f'Build failed: {extension_agent.NO_PR}'[:120]
        url = f'/api/agents/{turn.agent_id}/sessions/'
        self.assertEqual(self.client.get(url).json()[0]['build_failed'], why)
        extension_agent.pr_opened(self.say(turn.agent, turn.session, 'open it'), PR)
        self.assertEqual(self.client.get(url).json()[0]['build_failed'], '')

    def test_a_builds_chat_names_who_pressed_build(self):
        _build, turn = self.started()
        chats = self.client.get(f'/api/agents/{turn.agent_id}/sessions/').json()
        self.assertEqual(chats[0]['by'], 'You')
        other = type(self.user).objects.create_user(
            'asha', 'a@example.com', 'pw', first_name='Asha'
        )
        self.assertEqual(
            agents_chats.sessions(turn.agent, '', other.pk, actor=SYSTEM)[0]['by'], 'me'
        )


class TitleTests(SimpleTestCase):
    def test_a_branch_is_not_given_the_type_its_title_names_twice(self):
        mint = branch_naming.mint_branch
        tpl = '{type}/{ticket}-{slug}'
        self.assertEqual(mint('fix: adjust hero margin', 'a1', 'x', tpl, issue='KAN-24'),
                         'fix/KAN-24-adjust-hero-margin')  # fmt: skip
        self.assertEqual(mint('feat: card background tint', 'a1', 'x', tpl, issue='KAN-25'),
                         'feat/KAN-25-card-background-tint')  # fmt: skip
        # The type the title names is the branch's, so branch and title agree.
        self.assertEqual(mint('fix: change hero title', 'a1', 'x', tpl, issue='KAN-28'),
                         'fix/KAN-28-change-hero-title')  # fmt: skip
        self.assertEqual(mint('fix the hero', 'a1', 'x', tpl, issue='K-1'), 'fix/K-1-fix-the-hero')
        self.assertEqual(mint('fix: hero', 'a1', 'x', 'work/{slug}'), 'work/fix-hero-a1')

    def test_a_description_does_not_end_with_a_coding_tools_signature(self):
        own = agents_issues._own_words
        sign = '🤖 Generated with [Claude Code](https://claude.com/claude-code)'
        self.assertEqual(own(f'Changes the hero.\n\n{sign}'), 'Changes the hero.')
        self.assertEqual(
            own(f'Changes.\n\n---\n{sign}\n\nCo-Authored-By: Claude <noreply@anthropic.com>'),
            'Changes.',
        )
        kept = 'The table is generated with a script.\n\nCo-Authored-By: Asha <a@example.com>'
        self.assertEqual(own(kept), kept)

    def test_a_title_that_names_its_type_is_not_given_it_twice(self):
        render = branch_naming.render_pr_title
        self.assertEqual(render('fix: change hero title', 'a1', '{type}: {title}'),
                         'fix: change hero title')  # fmt: skip
        self.assertEqual(render('feat(ui): add a name field', 'a1', '{type}: {title}'),
                         'feat: add a name field')  # fmt: skip
        self.assertEqual(
            render('fix: change hero title', 'a1', '{title}'), 'fix: change hero title'
        )
        self.assertEqual(render('fix the hero', 'a1', '{type}: {title}')[-12:], 'fix the hero')


class SideTests(SimpleTestCase):
    def test_a_declaration_with_no_side_reads_as_before(self):
        class E:
            intent = {
                'declarations': [{'property': 'padding', 'side': 'all', 'from': '1px', 'to': '2px'}]
            }

        self.assertEqual(extension_marks.change_lines(E()), ['padding: 1px → 2px'])
