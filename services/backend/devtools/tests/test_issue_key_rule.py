"""Issue keys, phase 2: the workspace's commit-message format, its "Require an issue key"
rule, the hold that enforces it before any model runs, and the branch named again when a key
is linked.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_issue_key_rule
"""

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, tag

from .. import commit_naming, issue_key_rule
from ..factories import mkproject
from ..models import IssueLink, RunSession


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


@tag('desktop')
class RequireAnIssueKeyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('ikr_user', 'ikr@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.ws = self.project.workspace
        self.client.force_login(self.user)
        self.stream = RunSession.objects.create(
            owner=self.user, project=self.project, name='Login', base_branch='feat/login-fix-s1'
        )

    def _naming(self, **fields):
        return self.client.put(
            f'/api/devtools/workspaces/{self.ws.id}/naming/', data=fields,
            content_type='application/json',
        )  # fmt: skip

    def _held(self):
        return issue_key_rule.chat_held(RunSession.objects.get(pk=self.stream.pk))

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

    def test_work_without_a_key_is_held_and_says_why(self):
        self._require('branch')
        held = self._held()
        self.assertIn('requires a ticket key matching UF-\\d+: the branch name needs one', held)
        self.assertIn('Link a ticket', held)

    def _link(self, key='UF-12'):
        url = f'/api/devtools/streams/{self.stream.id}/issue/?project_id={self.project.id}'
        r = self.client.put(url, data={'issue_key': key}, content_type='application/json')
        self.assertEqual(r.status_code, 200, r.content)
        return r.json()

    def test_a_key_linked_before_any_work_renames_the_branch_with_it(self):
        self._require('branch', branch_template='{type}/{ticket}-{slug}')
        self.assertNotEqual(self._held(), '')
        out = self._link()
        self.assertEqual(out['base_branch'], 'feat/UF-12-login')
        self.assertEqual(self._held(), '')

    def test_a_key_linked_after_work_keeps_the_branch_and_says_to_start_anew(self):
        RunSession.objects.filter(pk=self.stream.pk).update(build_changes={'files': []})
        self._require('branch', branch_template='{type}/{ticket}-{slug}')
        out = self._link()
        self.assertEqual(out['base_branch'], 'feat/login-fix-s1')
        held = self._held()
        self.assertIn('start a new workstream with this ticket', held)
        self.assertNotIn('Workspace settings', held)

    def test_a_linked_key_in_the_pr_title_releases_the_hold(self):
        self._require('pr_title', pr_title_template='{type}: {title} ({ticket})')
        self.assertIn('PR title needs one', self._held())
        IssueLink.objects.create(session=self.stream, key='UF-12')
        self.assertEqual(self._held(), '')
        # The workstream's branch is `feat/…`: the title says what the branch says.
        names = issue_key_rule.chat_names(RunSession.objects.get(pk=self.stream.pk))
        self.assertEqual(names['pr_title'], 'feat: Login (UF-12)')

    def test_a_key_the_commit_format_leaves_out_says_to_change_the_format(self):
        IssueLink.objects.create(session=self.stream, key='UF-12')
        self._require('commits', commit_template='{type}:')
        held = self._held()
        self.assertIn('commit messages', held)
        self.assertIn('{ticket}', held)

    def test_each_steps_commit_head_carries_the_key(self):
        IssueLink.objects.create(session=self.stream, key='UF-12')
        self._require('commits', commit_template='{ticket} {type}:')
        names = issue_key_rule.chat_names(RunSession.objects.get(pk=self.stream.pk))
        self.assertEqual(names['commits'], 'UF-12 feat:')
        self.assertEqual(self._held(), '')

    def test_turning_the_rule_off_releases_held_work(self):
        self._require('branch')
        self.assertNotEqual(self._held(), '')
        self._naming(require_issue_key=False)
        self.assertEqual(self._held(), '')

    def test_turning_the_rule_on_clears_the_suggestion(self):
        self.ws.issue_key_suggestion = {'pattern': 'UF-\\d+', 'required_in': ['commits']}
        self.ws.save(update_fields=['issue_key_suggestion'])
        self.assertEqual(self._require('commits')['issue_key_suggestion'], {})

    def test_the_preview_renders_a_whole_commit_message(self):
        r = self.client.post(
            f'/api/devtools/workspaces/{self.ws.id}/naming/preview/',
            data={'commit_template': '{ticket} {type}:'}, content_type='application/json',
        ).json()  # fmt: skip
        self.assertEqual(r['commit']['rendered'], 'feat: Checkout redesign')
        self.assertEqual(r['commit']['rendered_with_issue'], 'PROJ-123 feat: Checkout redesign')
        self.assertEqual(r['defaults']['commit'], '{ticket}:')
