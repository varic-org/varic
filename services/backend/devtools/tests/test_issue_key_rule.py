"""Issue keys, phase 2: the workspace's commit-message format, its "Require an issue key"
rule, the hold at claim that enforces it before any model runs, and what a push refused for
a commit message leaves behind.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_issue_key_rule
"""

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, tag

from .. import commit_naming, issue_key_rule
from ..factories import mkproject
from ..models import DevToolsTicket, IssueLink, Run, RunnerToken, RunSession
from .test_delivery_truth import _Base

COMMIT_HOOK = (
    'remote: [commit-msg] Commit message does not contain a JIRA issue key\n'
    ' ! [remote rejected] feat/x -> feat/x (pre-receive hook declined)\n'
)
BRANCH_HOOK = (
    'remote: Branch name "feat/x" is not allowed.\n'
    'remote: Example: feat/UF-1234-add-login-button\n'
    ' ! [remote rejected] feat/x -> feat/x (pre-receive hook declined)\n'
)


@tag('desktop')
class CommitHeadTests(SimpleTestCase):
    def test_the_default_is_the_key_or_nothing(self):
        self.assertEqual(commit_naming.render_head('', 'Fix login', 'UF-7'), 'UF-7:')
        self.assertEqual(commit_naming.render_head('', 'Fix login'), '')

    def test_a_template_names_the_ticket_and_type(self):
        head = commit_naming.render_head('{ticket} {type}:', 'Fix login', 'UF-7')
        self.assertEqual(head, 'UF-7 fix:')

    def test_an_empty_ticket_leaves_no_stray_brackets_or_colon(self):
        self.assertEqual(commit_naming.render_head('[{ticket}] {type}:', 'Add x'), 'feat:')
        self.assertEqual(commit_naming.render_head('{ticket}:', 'Add x'), '')

    def test_only_ticket_and_type_are_allowed(self):
        for bad in ('{slug}: ', '{id}', '{issue}', '{tikcet}'):
            with self.subTest(template=bad), self.assertRaises(commit_naming.InvalidTemplateError):
                commit_naming.validate_commit_template(bad)


@tag('desktop')
class RuleValidationTests(SimpleTestCase):
    def test_a_pattern_that_could_backtrack_forever_is_refused(self):
        for bad in ('(a+)+', '([A-Z]*)*-\\d+', '(x{1,9})+', '(a)\\1', 'a+' * 13, 'x' * 121):
            with self.subTest(pattern=bad), self.assertRaises(issue_key_rule.InvalidTemplateError):
                issue_key_rule.validate(True, bad, ['branch'])

    def test_only_patterns_with_a_real_bound_are_kept(self):
        for bad in ('(a|aa)+$', '(\\w|\\d)+x', '.*' * 12 + '!', 'a?' * 30 + 'a' * 30, '\\d+5\\d+'):
            with self.subTest(pattern=bad), self.assertRaises(issue_key_rule.InvalidTemplateError):
                issue_key_rule.validate(True, bad, ['branch'])
        for good in ('UF-\\d+', '[A-Z]+-\\d+', '[A-Z][A-Z0-9]+-[0-9]{1,6}', '^(feat|fix)/[A-Z]{2,10}-\\d+',
                     '(?:UF|ENG)-\\d+', 'feat/.*UF-1', '\\bUF-\\d+\\b'):  # fmt: skip
            with self.subTest(pattern=good):
                self.assertEqual(issue_key_rule.validate(True, good, ['branch'])[0], good)

    def test_a_pattern_that_does_not_compile_is_refused(self):
        with self.assertRaises(issue_key_rule.InvalidTemplateError):
            issue_key_rule.validate(True, '[A-Z', ['branch'])

    def test_on_needs_a_pattern_and_a_place_from_the_three(self):
        for pattern, places in (('', ['branch']), ('UF-\\d+', []), ('UF-\\d+', ['title'])):
            with self.subTest(pattern=pattern, places=places):
                with self.assertRaises(issue_key_rule.InvalidTemplateError):
                    issue_key_rule.validate(True, pattern, places)

    def test_places_keep_their_order_and_off_keeps_what_was_typed(self):
        self.assertEqual(
            issue_key_rule.validate(True, 'UF-\\d+', ['commits', 'branch']),
            ('UF-\\d+', ['branch', 'commits']),
        )
        self.assertEqual(issue_key_rule.validate(False, '', []), ('', []))

    def test_a_refusal_suggests_the_rule_in_the_place_it_refused(self):
        self.assertEqual(
            issue_key_rule.suggestion('commit_refused', COMMIT_HOOK),
            {'pattern': '[A-Z][A-Z0-9]+-\\d+', 'required_in': ['commits']},
        )
        self.assertEqual(
            issue_key_rule.suggestion('branch_refused', BRANCH_HOOK),
            {'pattern': 'UF-\\d+', 'required_in': ['branch']},
        )
        self.assertEqual(issue_key_rule.suggestion('branch_refused', 'Branch name too long'), {})
        self.assertEqual(issue_key_rule.suggestion('push_refused', COMMIT_HOOK), {})


@tag('desktop')
class RequireAnIssueKeyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ikr_user', 'ikr@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.ws = self.project.workspace
        self.client.force_login(self.user)
        self.token = RunnerToken.objects.create(project=self.project).token
        self.stream = RunSession.objects.create(
            owner=self.user, project=self.project, name='Login', auto_close=False,
            base_branch='feat/login-fix-s1',
        )  # fmt: skip
        self.ticket = DevToolsTicket.objects.create(
            id='S1-001', agent='a', type='feature', status='queued', prerequisites=[],
            what_to_do='Fix login', acceptance_criteria=[], notes='', owner=self.user,
            project=self.project, stream=self.stream,
        )  # fmt: skip

    def _naming(self, **fields):
        return self.client.put(
            f'/api/devtools/workspaces/{self.ws.id}/naming/', data=fields,
            content_type='application/json',
        )  # fmt: skip

    def _claim(self, caps='user-branch,commit-prefix'):
        return self.client.get(
            f'/api/devtools/runner/next-job-v2/?caps={caps}',
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )

    def _stream(self):
        r = self.client.get(f'/api/devtools/streams/?project_id={self.project.id}')
        return next(s for s in r.json() if s['id'] == self.stream.id)

    def _require(self, *places, pattern='UF-\\d+', **more):
        r = self._naming(
            require_issue_key=True, issue_key_pattern=pattern, issue_key_required_in=places,
            **more,
        )  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_the_rule_is_off_until_turned_on_and_saves_with_naming(self):
        body = self.client.get(f'/api/devtools/workspaces/{self.ws.id}/naming/').json()
        self.assertEqual(
            (body['require_issue_key'], body['commit_template'], body['issue_key_suggestion']),
            (False, '', {}),
        )
        body = self._require('branch', 'commits', commit_template='{ticket} {type}:')
        self.assertEqual(body['issue_key_required_in'], ['branch', 'commits'])
        self.assertEqual(body['commit_template'], '{ticket} {type}:')

    def test_a_bad_pattern_is_refused_under_its_field(self):
        r = self._naming(
            require_issue_key=True, issue_key_pattern='(a+)+', issue_key_required_in=['branch']
        )
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()['field'], 'issue_key_pattern')

    def test_work_without_a_key_is_held_before_any_run_and_says_why(self):
        self._require('branch')
        self.assertEqual(self._claim().status_code, 204)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.status, 'queued')
        self.assertIn('branch name needs a ticket key matching UF-\\d+', self.ticket.held_reason)
        self.assertIn('Link a ticket', self.ticket.held_reason)
        self.assertEqual(self._stream()['held_reason'], self.ticket.held_reason)
        self.assertFalse(Run.objects.filter(session=self.stream).exists())

    def _link(self, key='UF-12'):
        url = f'/api/devtools/streams/{self.stream.id}/issue/?project_id={self.project.id}'
        r = self.client.put(url, data={'issue_key': key}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_a_key_linked_before_any_run_renames_the_branch_with_it(self):
        self._require('branch', branch_template='{type}/{ticket}-{slug}')
        self.assertEqual(self._claim().status_code, 204)  # held: no key yet
        out = self._link()
        self.assertEqual((out['base_branch'], out['held_reason']), ('feat/UF-12-login', ''))
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.held_reason, '')  # said at once, not at the next claim
        claim = self._claim()
        self.assertEqual(claim.status_code, 200, claim.content)

    def test_a_key_linked_after_work_keeps_the_branch_and_offers_another_name(self):
        Run.objects.create(owner=self.user, project=self.project, session=self.stream)
        self._require('branch', branch_template='{type}/{ticket}-{slug}')
        out = self._link()
        self.assertEqual(out['base_branch'], 'feat/login-fix-s1')
        self.assertIn('start a new workstream with this ticket', out['held_reason'])
        self.assertNotIn('Change Naming', out['held_reason'])
        self.assertIsNone(out['keyed_push'])

    def test_a_linked_key_in_the_pr_title_releases_the_hold(self):
        self._require('pr_title', pr_title_template='{type}: {title} ({ticket})')
        self.assertEqual(self._claim().status_code, 204)
        IssueLink.objects.create(session=self.stream, key='UF-12')
        claim = self._claim()
        self.assertEqual(claim.status_code, 200, claim.content)
        # The workstream's branch is `feat/…`: the title says what the branch says.
        self.assertEqual(claim.json()['pr_title'], 'feat: Fix login (UF-12)')
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.held_reason, '')

    def test_a_key_the_commit_format_leaves_out_says_to_change_the_format(self):
        IssueLink.objects.create(session=self.stream, key='UF-12')
        self._require('commits', commit_template='{type}:')
        self.assertEqual(self._claim().status_code, 204)
        self.ticket.refresh_from_db()
        self.assertIn('commit messages', self.ticket.held_reason)
        self.assertIn('{ticket}', self.ticket.held_reason)

    def test_the_claim_carries_each_tickets_rendered_commit_head(self):
        IssueLink.objects.create(session=self.stream, key='UF-12')
        self._require('commits', commit_template='{ticket} {type}:')
        claim = self._claim().json()
        self.assertEqual(claim['commit_prefix'], {'S1-001': 'UF-12 fix:'})

    def test_the_default_commit_format_sends_nothing(self):
        self.assertEqual(self._claim().json()['commit_prefix'], {})

    def test_a_runner_that_cannot_write_the_head_gets_no_key_required_work(self):
        IssueLink.objects.create(session=self.stream, key='UF-12')
        self._require('commits', commit_template='{ticket}:')
        self.assertEqual(self._claim(caps='user-branch').status_code, 204)
        self.assertEqual(self._claim().status_code, 200)

    def test_turning_the_rule_off_releases_held_work(self):
        self._require('branch')
        self._claim()
        self._naming(require_issue_key=False)
        self.assertEqual(self._claim().status_code, 200)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.held_reason, '')

    def test_the_preview_renders_a_whole_commit_message(self):
        r = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/naming/preview/',
            data={'commit_template': '{ticket} {type}:'}, content_type='application/json',
        ).json()  # fmt: skip
        self.assertEqual(r['commit']['rendered'], 'feat: Checkout redesign')
        self.assertEqual(r['commit']['rendered_with_issue'], 'PROJ-123 feat: Checkout redesign')
        self.assertEqual(r['defaults']['commit'], '{ticket}:')


@tag('desktop')
class ACommitRefusalSuggestsTheRuleTests(_Base):
    def _complete(self, kind, text):
        job = self.job(self.ticket('S1-001', status='in_progress'), 'running')
        r = self.runner(
            'post', f'/api/devtools/runner/jobs/{job.id}/complete/',
            {'status': 'failed', 'error_kind': 'delivery', 'error_message': 'git push failed',
             'delivery_failure_kind': kind, 'delivery_server_text': text},
        )  # fmt: skip
        self.assertEqual(r.status_code, 200, r.content)
        self.project.workspace.refresh_from_db()
        return self.project.workspace

    def test_a_commit_refusal_is_kept_as_a_suggestion_while_the_rule_is_off(self):
        ws = self._complete('commit_refused', COMMIT_HOOK)
        self.assertEqual(ws.issue_key_suggestion['required_in'], ['commits'])

    def test_turning_the_rule_on_clears_the_suggestion(self):
        ws = self._complete('commit_refused', COMMIT_HOOK)
        r = self.client.put(
            f'/api/devtools/workspaces/{ws.id}/naming/',
            data={'require_issue_key': True, 'issue_key_pattern': 'UF-\\d+',
                  'issue_key_required_in': ['commits']},
            content_type='application/json',
        )  # fmt: skip
        self.assertEqual(r.json()['issue_key_suggestion'], {})

    def test_a_refusal_with_the_rule_on_suggests_nothing(self):
        ws = self.project.workspace
        ws.require_issue_key, ws.issue_key_pattern = True, 'UF-\\d+'
        ws.issue_key_required_in = ['branch']
        ws.save()
        self.assertEqual(self._complete('commit_refused', COMMIT_HOOK).issue_key_suggestion, {})


@tag('desktop')
class AKeyedNameForARefusedDeliveryTests(_Base):
    def test_the_held_strip_offers_the_refused_delivery_under_the_keyed_name(self):
        self.job(self.ticket('S1-001'), 'failed', 'delivery', 'git push failed')
        self.ticket('S1-002', status='queued')
        ws = self.project.workspace
        ws.require_issue_key, ws.issue_key_pattern = True, 'UF-\\d+'
        ws.issue_key_required_in, ws.branch_template = ['branch'], '{type}/{ticket}-{slug}'
        ws.save()
        url = f'/api/devtools/streams/{self.stream.id}/issue/?project_id={self.project.id}'
        out = self.client.put(
            url, data={'issue_key': 'UF-12'}, content_type='application/json'
        ).json()
        self.assertEqual(out['base_branch'], 'runner/feat/s1')
        self.assertIn('push it under a name with the key', out['held_reason'])
        self.assertEqual(
            out['keyed_push'], {'ticket_id': 'S1-001', 'branch': 'feat/UF-12-checkout'}
        )
