from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from llm_core.catalog.pricing import compute_cost_usd

from ..factories import mkproject
from ..models import (
    Feedback,
)
from ..slugs import SLUG_RE, repo_slug


class PricingTests(TestCase):
    def test_known_model_returns_decimal(self):
        result = compute_cost_usd('claude-sonnet-4-6', 1_000_000, 1_000_000)
        # 1M input * $3/M + 1M output * $15/M = $18.00
        self.assertIsInstance(result, Decimal)
        self.assertEqual(result, Decimal('18.00'))

    def test_unknown_model_returns_none(self):
        with self.assertLogs('llm_core.catalog.pricing', level='WARNING') as cm:
            result = compute_cost_usd('gpt-99', 100, 100)
        self.assertIsNone(result)
        self.assertTrue(any('Unknown model for pricing: gpt-99' in line for line in cm.output))

    def test_a_model_on_the_users_own_server_costs_nothing_and_warns_nothing(self):
        with self.assertNoLogs('llm_core.catalog.pricing'):
            self.assertEqual(compute_cost_usd('endpoint/qwen3:8b', 1000, 1000), Decimal('0'))

    def test_zero_tokens_returns_zero(self):
        result = compute_cost_usd('claude-haiku-4-5', 0, 0)
        self.assertEqual(result, Decimal('0'))


class SlugTest(TestCase):
    def test_sanitizes_dot_underscore_uppercase(self):
        self.assertEqual(repo_slug('Owner/My.Repo'), 'owner-my-repo')
        self.assertEqual(repo_slug('a_b/c.d'), 'a-b-c-d')
        self.assertIsNotNone(SLUG_RE.match(repo_slug('Weird__Name//x')))

    def test_two_projects_same_repo_distinct_slugs(self):
        u = User.objects.create_user('slug_u', 's@t.com', 'pw')
        p1 = mkproject(name='P1', github_repo='org/app', owner=u)
        p2 = mkproject(name='P2', github_repo='org/app', owner=u)
        s1 = f'{p1.id}-{repo_slug(p1.github_repo)}'
        s2 = f'{p2.id}-{repo_slug(p2.github_repo)}'
        self.assertNotEqual(s1, s2)


class FeedbackTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('fbuser', 'fb@example.com', 'pw12345678')
        self.staff = User.objects.create_superuser('fbstaff', 'staff@example.com', 'pw12345678')

    def test_submit_creates_feedback(self):
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/feedback/',
            data={
                'type': 'issue',
                'body': 'the button spins forever',
                'source': 'web',
                'page': '/devtools',
            },
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        out = resp.json()
        self.assertEqual(out['type'], 'issue')
        self.assertEqual(out['status'], 'open')
        self.assertEqual(out['submitted_by'], 'fbuser')

    def test_empty_body_rejected(self):
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/feedback/',
            data={'type': 'idea', 'body': '   '},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400)

    def test_x_voice_token_submits_without_session(self):
        with patch.dict('os.environ', {'VOICE_TOKEN': 'secret-xyz'}):
            resp = self.client.post(
                '/api/devtools/feedback/',
                data={'type': 'issue', 'body': 'from desktop'},
                content_type='application/json',
                headers={'X-Voice-Token': 'secret-xyz'},
            )
        self.assertEqual(resp.status_code, 200, resp.content)

    def test_list_is_staff_only(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get('/api/devtools/feedback/').status_code, 403)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get('/api/devtools/feedback/').status_code, 200)

    def test_patch_status_staff_only(self):
        fb = Feedback.objects.create(type='issue', body='x')
        self.client.force_login(self.staff)
        resp = self.client.patch(
            f'/api/devtools/feedback/{fb.id}/',
            data={'status': 'fixed', 'resolution_note': 'done'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['status'], 'fixed')

    def test_submit_with_logs_sets_has_logs_but_omits_blob(self):
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/feedback/',
            data={'type': 'issue', 'body': 'boom', 'logs': 'H4sICO=='},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        out = resp.json()
        self.assertTrue(out['has_logs'])
        self.assertNotIn('logs', out)  # blob never rides the create response
        fb = Feedback.objects.get(id=out['id'])
        self.assertEqual(fb.logs, 'H4sICO==')

    def test_submit_without_logs_has_logs_false(self):
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/feedback/',
            data={'type': 'idea', 'body': 'no logs here'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(resp.json()['has_logs'])
        self.assertIsNone(Feedback.objects.get(id=resp.json()['id']).logs)

    def test_logs_over_cap_rejected_422(self):
        self.client.force_login(self.user)
        resp = self.client.post(
            '/api/devtools/feedback/',
            data={'type': 'issue', 'body': 'huge', 'logs': 'x' * 2_800_001},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 422, resp.content)
        self.assertEqual(Feedback.objects.count(), 0)

    def test_list_reports_has_logs_without_blob(self):
        Feedback.objects.create(type='issue', body='a', logs='BLOB')
        Feedback.objects.create(type='issue', body='b')
        self.client.force_login(self.staff)
        items = self.client.get('/api/devtools/feedback/').json()
        by_body = {i['body']: i for i in items}
        self.assertTrue(by_body['a']['has_logs'])
        self.assertFalse(by_body['b']['has_logs'])
        self.assertNotIn('logs', by_body['a'])

    def test_get_logs_returns_blob_staff_only(self):
        fb = Feedback.objects.create(type='issue', body='x', logs='THEBLOB')
        # non-staff → 403
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(f'/api/devtools/feedback/{fb.id}/logs/').status_code, 403)
        # staff → the raw blob
        self.client.force_login(self.staff)
        resp = self.client.get(f'/api/devtools/feedback/{fb.id}/logs/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json(), {'id': fb.id, 'logs': 'THEBLOB'})

    def test_get_logs_404_unknown(self):
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get('/api/devtools/feedback/99999/logs/').status_code, 404)

    def test_get_logs_rejects_voice_token_caller(self):
        # The logs blob is session/staff-only. Unlike POST /feedback/, this route must NOT
        # accept the shared X-Voice-Token — pin it so nobody adds _voice_token_auth later.
        fb = Feedback.objects.create(type='issue', body='x', logs='SECRET')
        with patch.dict('os.environ', {'VOICE_TOKEN': 'secret-xyz'}):
            resp = self.client.get(
                f'/api/devtools/feedback/{fb.id}/logs/', headers={'X-Voice-Token': 'secret-xyz'}
            )
        self.assertEqual(resp.status_code, 401, resp.content)


class _ToolsReader:
    """A `box_code` reader answering with `llm_core.tools` -- what the box's executor runs."""

    offline = False
    box_name = 'test-box'

    def __init__(self, root):
        self.root = root

    def read(self, path):
        from llm_core import tools

        return tools.read_file(path, project_root=self.root)

    def grep(self, pattern, extension=None, path=None):
        from llm_core import tools

        return tools.grep_code(pattern, extension=extension, project_root=self.root, path=path)


class CloudChatToolDispatchTest(TestCase):
    """FB-33 / R135, the cloud half of the tool dispatch.

    The search BEHAVIOUR — containment, path scoping and its escape refusal, the
    root-only build/dist prune, extension normalisation, every outcome message — is
    `llm_core.tools`, which the box runs for cloud chat and desktop runs for local chat,
    covered without a database by `services/orchestrator/tests/test_grep_honesty*.py`.
    Here the reader is that same code over a temp dir, standing where the box stands.

    What is left here is the dispatch api.py owns: the `path` argument reaching the tool,
    the instrumentation, and the status line the user watches. Those need api.py, which
    needs Django, which needs Postgres — so these are NOT run by infra/scripts/preflight.sh.
    Run them with `manage.py test devtools`.
    """

    def setUp(self):
        import tempfile
        from pathlib import Path

        self.root = Path(tempfile.mkdtemp()) / 'repo'
        (self.root / 'frontend' / 'js').mkdir(parents=True)
        (self.root / 'frontend' / 'js' / 'Summary.tsx').write_text(
            'const label = "Project details set to default"\n', encoding='utf-8'
        )
        (self.root / 'backend').mkdir()
        (self.root / 'backend' / 'views.py').write_text('def index(): pass\n', encoding='utf-8')

    def _run(self, **tool_input):
        from ..api import _execute_tool

        return _execute_tool('grep_code', tool_input, reader=_ToolsReader(self.root))

    def test_the_path_argument_reaches_the_tool(self):
        scoped = self._run(pattern='Project details', path='frontend')
        self.assertIn('frontend/js/Summary.tsx', scoped)
        elsewhere = self._run(pattern='Project details', path='backend')
        self.assertTrue(elsewhere.startswith('[no matches]'), elsewhere)
        self.assertIn("'backend/'", elsewhere)

    def test_an_omitted_path_still_searches_the_whole_project(self):
        self.assertIn('frontend/js/Summary.tsx', self._run(pattern='Project details'))

    def test_an_escaping_path_is_refused_not_raised(self):
        out = self._run(pattern='Project details', path='../..')
        self.assertIn('escapes the project root', out)

    def test_the_cloud_never_reports_absence_from_the_codebase(self):
        out = self._run(pattern='a-string-that-is-really-not-here')
        self.assertNotIn('not found in the codebase', out)
        self.assertIn('FOR WHAT WAS SEARCHED', out)

    def test_the_status_line_names_the_scope_the_user_is_watching(self):
        from ..api import _tool_status_text

        text = _tool_status_text(
            'grep_code', {'pattern': 'X', 'extension': '.tsx', 'path': 'frontend'}
        )
        self.assertIn('in .tsx files', text)
        self.assertIn('under frontend', text)
        self.assertEqual(_tool_status_text('grep_code', {'pattern': 'X'}), 'Searching for "X"...')

    # ── R135's "every tool call is recorded", cloud side ─────────────────────
    def test_every_cloud_tool_call_is_logged_with_its_outcome(self):
        with self.assertLogs('varic.devtools', level='INFO') as captured:
            self._run(pattern='nothing-here', path='backend', extension='py')
        line = next(m for m in captured.output if 'grep_code' in m)
        self.assertIn('path=backend', line)
        self.assertIn('extension=py', line)
        self.assertIn('no-matches', line)
        self.assertIn('ms', line)

    def test_the_cloud_log_never_carries_the_search_pattern(self):
        secret = 'sk-ant-api03-REALLOOKINGSECRET-abc123'
        with self.assertLogs('varic.devtools', level='INFO') as captured:
            self._run(pattern=secret)
        line = next(m for m in captured.output if 'grep_code' in m)
        self.assertNotIn(secret, line)
        self.assertNotIn('sk-ant', line)
        self.assertIn(f'len={len(secret)}', line)

    def test_a_read_is_logged_too(self):
        from ..api import _execute_tool

        with self.assertLogs('varic.devtools', level='INFO') as captured:
            _execute_tool(
                'read_file', {'path': 'frontend/js/Summary.tsx'}, reader=_ToolsReader(self.root)
            )
        self.assertTrue(any('read_file' in m for m in captured.output))

    def test_an_unknown_tool_is_still_a_string(self):
        from ..api import _execute_tool

        self.assertIn('Unknown tool', _execute_tool('nope', {}, reader=_ToolsReader(self.root)))
