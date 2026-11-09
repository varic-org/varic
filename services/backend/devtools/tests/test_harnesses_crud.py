"""Harness CRUD: what migration 0073/0083/0086 seeded, what the picker lists, and
the guards on create/update/delete — builtins are read-only, another user's row is
invisible and unassignable, and owner-CASCADE outranks the project FK.

Split out of the app-level `devtools/tests.py` (2026-08-22); per-slot effort lives
in test_harnesses_effort.py, assignment and the claim-time snapshot in
test_harnesses_claim.py.
"""

import json as _json

from django.contrib.auth.models import User
from django.test import TestCase

from ..harness.harnesses import HarnessMixin
from ..models import DevToolsHarness, Project


class HarnessTest(HarnessMixin, TestCase):
    """Harnesses (user-configurable model bundles): CRUD + builtin-readonly guards.
    Builtins are seeded by migration 0073."""

    def test_builtins_seeded(self):
        # The three VENDOR built-ins (0083, retiered 0086) plus the three
        # CROSS-VENDOR built-ins (0086) plus quick_fix. Fast/Balanced/Quality
        # were removed in 0084.
        builtins = DevToolsHarness.objects.filter(is_builtin=True)
        self.assertEqual(builtins.count(), 7)
        self.assertEqual(
            set(builtins.values_list('id', flat=True)),
            {
                'claude',
                'codex',
                'gemini',
                'claude_codex',
                'claude_gemini',
                'claude_codex_gemini',
                'quick_fix',
            },
        )
        # The model columns are EXPLICIT ids since 0086 — cloud _harness_config
        # returns them RAW (no cloud-side per-vendor re-resolution exists), so
        # the 0083 claude placeholders WERE what codex/gemini projects ran.
        # Every builtin row must name its own vendor's models.
        claude = builtins.get(id='claude')
        self.assertEqual(claude.name, 'Claude')
        self.assertTrue(claude.premap_enabled)
        self.assertTrue(claude.arch_review_enabled)
        self.assertEqual(claude.worker_model, 'claude-sonnet-4-6')
        self.assertEqual(claude.review_model, 'claude-opus-4-8')
        self.assertEqual((claude.worker_effort, claude.review_effort), ('medium', 'high'))
        gemini = builtins.get(id='gemini')
        self.assertEqual(gemini.name, 'Gemini')
        self.assertEqual(gemini.worker_model, 'gemini-3.6-flash')
        self.assertEqual(gemini.review_model, 'gemini-3.1-pro-preview')
        # Gemini rows carry no reasoning_levels in the catalog → efforts NULL,
        # never a value the runtime flag can't deliver (FB-19 rule).
        self.assertIsNone(gemini.worker_effort)
        self.assertIsNone(gemini.review_effort)
        codex = builtins.get(id='codex')
        self.assertEqual(codex.worker_model, 'gpt-5.6-terra')
        self.assertEqual(codex.review_model, 'gpt-5.6-sol')
        quick_fix = builtins.get(id='quick_fix')
        self.assertEqual(quick_fix.worker_model, 'claude-sonnet-4-6')
        self.assertEqual(quick_fix.review_model, 'claude-sonnet-4-6')
        self.assertFalse(quick_fix.premap_enabled)
        self.assertFalse(quick_fix.arch_review_enabled)

    def test_level_to_builtin_mapping(self):
        # intelligence_level survives ONLY as the claim-time fallback for a project
        # that never picked a harness, and every level now lands on the Claude
        # default: Fast/Balanced/Quality were removed (0084), and a per-tier crew
        # here would resurrect the vocabulary that removal was for.
        from ..api import _harness_config

        for level, expected in (
            ('low', 'Claude'),
            ('medium', 'Claude'),
            ('high', 'Claude'),
            ('bogus', 'Claude'),
        ):
            self.project.intelligence_level = level
            self.assertEqual(_harness_config(self.project)['name'], expected)

    def test_list_returns_builtins_and_catalog(self):
        resp = self.client.get('/api/devtools/harnesses/')
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(
            {h['id'] for h in body['harnesses']},
            {
                'claude',
                'codex',
                'gemini',
                'claude_codex',
                'claude_gemini',
                'claude_codex_gemini',
                'quick_fix',
            },
        )
        # Cross-vendor rows are LISTED without being provider-PINNED (they have
        # no single vendor); quick_fix stays unlisted.
        by_id = {h['id']: h for h in body['harnesses']}
        self.assertTrue(by_id['claude_codex']['listed'])
        self.assertEqual(by_id['claude_codex']['provider'], '')
        self.assertFalse(by_id['quick_fix']['listed'])
        # Derived from the generated catalog, not a hand list — the hand list
        # silently rotted (backend has no Python CI) the moment rows were added.
        #
        # EXACT set equality still holds, and it is still worth something, because this
        # request carries NO `project_id`: that is the Create Project case, where there is
        # no server whose rows an overlay would be. With a project in scope the static set
        # is a SUBSET — `test_endpoint_catalog_overlay` owns that half, and asserts the
        # subset relation rather than weakening this one.
        from ..model_catalog_gen import SELECTABLE

        self.assertEqual({m['id'] for m in body['models']}, {m['id'] for m in SELECTABLE})
        # FB-19: the picker keys the thinking row off reasoning_levels.
        # Round 2: claude has a real --effort seam (opus carries the full
        # ladder); the codex ladder is live-proven 2026-08-10 against gpt-5.6
        # ('minimal' is the older 5.4/5.5 family's — the API 400s it); haiku
        # stays ladderless (the API rejects effort for it).
        by_id = {m['id']: m for m in body['models']}
        self.assertEqual(
            by_id['gpt-5.6-sol']['reasoning_levels'],
            ['none', 'low', 'medium', 'high', 'xhigh', 'max'],
        )
        self.assertEqual(
            by_id['claude-opus-4-8']['reasoning_levels'], ['low', 'medium', 'high', 'xhigh', 'max']
        )
        self.assertEqual(by_id['claude-haiku-4-5-20251001']['reasoning_levels'], [])

    def test_create_custom_harness(self):
        resp = self.client.post(
            '/api/devtools/harnesses/',
            data=_json.dumps(
                {
                    'name': 'My mix',
                    'description': 'd',
                    'worker_model': 'claude-sonnet-4-6',
                    'review_model': 'claude-opus-4-8',
                    'premap_enabled': True,
                    'arch_review_enabled': False,
                    'agent_models': {'bughunter': 'claude-sonnet-4-6'},
                }
            ),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertFalse(body['is_builtin'])
        h = DevToolsHarness.objects.get(id=body['id'])
        self.assertEqual(h.owner, self.user)
        self.assertEqual(h.worker_model, 'claude-sonnet-4-6')
        self.assertEqual(h.review_model, 'claude-opus-4-8')
        self.assertTrue(h.premap_enabled)
        self.assertEqual(h.agent_models, {'bughunter': 'claude-sonnet-4-6'})

    def test_create_rejects_a_malformed_model(self):
        # An unlisted vendor id is saved as typed (test_typed_model_ids); one with a space is not an id.
        resp = self.client.post(
            '/api/devtools/harnesses/',
            data=_json.dumps(
                {'name': 'X', 'worker_model': 'gpt 4', 'review_model': 'claude-sonnet-4-6'}
            ),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, resp.content)

    def test_create_rejects_unknown_agent_persona_and_model(self):
        for agent_models in ({'poet': 'claude-sonnet-4-6'}, {'bughunter': 'gpt 4'}):
            resp = self.client.post(
                '/api/devtools/harnesses/',
                data=_json.dumps(
                    {
                        'name': 'X',
                        'worker_model': 'claude-sonnet-4-6',
                        'review_model': 'claude-sonnet-4-6',
                        'agent_models': agent_models,
                    }
                ),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 400, resp.content)

    def test_update_builtin_rejected(self):
        resp = self.client.put(
            '/api/devtools/harnesses/claude/',
            data=_json.dumps({'name': 'Hacked'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn('read-only', resp.json()['detail'])
        self.assertEqual(DevToolsHarness.objects.get(id='claude').name, 'Claude')

    def test_update_custom(self):
        h = self._make_custom()
        resp = self.client.put(
            f'/api/devtools/harnesses/{h.id}/',
            data=_json.dumps({'name': 'Renamed', 'review_model': 'claude-opus-4-8'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        h.refresh_from_db()
        self.assertEqual(h.name, 'Renamed')
        self.assertEqual(h.review_model, 'claude-opus-4-8')
        # Untouched fields survive a partial update.
        self.assertEqual(h.worker_model, 'claude-haiku-4-5-20251001')

    def test_update_custom_rejects_a_malformed_model(self):
        h = self._make_custom()
        resp = self.client.put(
            f'/api/devtools/harnesses/{h.id}/',
            data=_json.dumps({'review_model': 'gpt 4'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, resp.content)

    def test_delete_builtin_rejected(self):
        resp = self.client.delete('/api/devtools/harnesses/claude/')
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertTrue(DevToolsHarness.objects.filter(id='claude').exists())

    def test_delete_assigned_conflict(self):
        h = self._make_custom()
        self.project.harness = h
        self.project.save()
        resp = self.client.delete(f'/api/devtools/harnesses/{h.id}/')
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn('1 project', resp.json()['detail'])
        self.assertTrue(DevToolsHarness.objects.filter(id=h.id).exists())

    def test_delete_unassigned(self):
        h = self._make_custom()
        resp = self.client.delete(f'/api/devtools/harnesses/{h.id}/')
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertFalse(DevToolsHarness.objects.filter(id=h.id).exists())

    def test_other_users_harness_hidden_and_unassignable(self):
        user2 = User.objects.create_user('ht_user2', 'ht2@test.com', 'pw')
        theirs = self._make_custom(owner=user2)
        resp = self.client.get('/api/devtools/harnesses/')
        self.assertNotIn(theirs.id, {h['id'] for h in resp.json()['harnesses']})
        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data=_json.dumps({'harness_id': theirs.id}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        resp = self.client.put(
            f'/api/devtools/harnesses/{theirs.id}/',
            data=_json.dumps({'name': 'Stolen'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 404, resp.content)

    def test_deleting_owner_cascades_past_harness_assignment(self):
        # A user's custom harness assigned to their own project must not block deleting
        # the user: owner-CASCADE deletes both project and harness in one operation
        # (Project.harness uses RESTRICT, not PROTECT, precisely for this).
        h = self._make_custom()
        self.project.harness = h
        self.project.save()
        uid = self.user.id
        self.user.delete()
        self.assertFalse(Project.objects.filter(owner_id=uid).exists())
        self.assertFalse(DevToolsHarness.objects.filter(id=h.id).exists())

    def test_create_rejects_blank_name(self):
        # Parity with the orchestrator mirror: a whitespace-only name is a 400.
        resp = self.client.post(
            '/api/devtools/harnesses/',
            data=_json.dumps(
                {
                    'name': '   ',
                    'worker_model': 'claude-sonnet-4-6',
                    'review_model': 'claude-sonnet-4-6',
                }
            ),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, resp.content)
