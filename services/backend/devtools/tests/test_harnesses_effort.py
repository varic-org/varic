"""Per-slot reasoning effort (FB-19) and the cross-vendor built-ins (0086): an
effort may only be stored when the model's catalog ladder carries it, a stale one
is dropped at write AND again at claim, and a cross harness must arrive with its
mixed vendors intact and demand a credential per vendor it bills to.

Split out of the app-level `devtools/tests.py` (2026-08-22).
"""

import json as _json

from django.test import TestCase

from ..harness.harnesses import HarnessMixin
from ..models import DevToolsConversation, DevToolsHarness


class HarnessEffortTest(HarnessMixin, TestCase):
    """The effort ladder and the cross-vendor rows: what the API accepts, what it
    drops, and what the claim-time resolved snapshot (NextJobOut.harness +
    Run.harness_config) ships to the runner."""

    # ── per-slot effort (FB-19) ──────────────────────────────────────────────
    def test_effort_persists_for_a_model_with_levels(self):
        resp = self.client.post(
            '/api/devtools/harnesses/',
            data=_json.dumps(
                {
                    'name': 'GPT mix',
                    'worker_model': 'gpt-5.6-luna',
                    'review_model': 'claude-sonnet-4-6',
                    'worker_effort': 'xhigh',
                }
            ),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['worker_effort'], 'xhigh')
        self.assertIsNone(body['review_effort'])
        h = DevToolsHarness.objects.get(id=body['id'])
        self.assertEqual(h.worker_effort, 'xhigh')
        self.assertIsNone(h.review_effort)

    def test_effort_rejected_for_a_model_without_levels(self):
        # Haiku has no reasoning_levels (round 2: Opus/Sonnet DO now);
        # 'minimal' is the 5.4/5.5 family's level, not on the live-proven 5.6
        # codex ladder; 'xhigh' is not on sonnet-4-6's.
        for payload in (
            {
                'name': 'X',
                'worker_model': 'claude-haiku-4-5-20251001',
                'review_model': 'claude-sonnet-4-6',
                'worker_effort': 'high',
            },
            {
                'name': 'X',
                'worker_model': 'gpt-5.6-luna',
                'review_model': 'claude-sonnet-4-6',
                'worker_effort': 'minimal',
            },
            {
                'name': 'X',
                'worker_model': 'claude-sonnet-4-6',
                'review_model': 'claude-sonnet-4-6',
                'worker_effort': 'xhigh',
            },
        ):
            resp = self.client.post(
                '/api/devtools/harnesses/',
                data=_json.dumps(payload),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 400, resp.content)

    def test_effort_none_is_a_level_not_unset(self):
        # 'none' is a real selectable level on the 5.6 codex ladder (live-proven
        # 2026-08-10, means "no reasoning") — it must store and round-trip as
        # the string 'none', never collapse into unset/NULL.
        resp = self.client.post(
            '/api/devtools/harnesses/',
            data=_json.dumps(
                {
                    'name': 'No thinking',
                    'worker_model': 'gpt-5.6-luna',
                    'review_model': 'claude-sonnet-4-6',
                    'worker_effort': 'none',
                }
            ),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['worker_effort'], 'none')
        h = DevToolsHarness.objects.get(id=body['id'])
        self.assertEqual(h.worker_effort, 'none')
        # And the claim-time wire dict ships it verbatim.
        from ..api import _harness_config

        self.project.harness = h
        self.project.save()
        self.assertEqual(_harness_config(self.project)['worker_effort'], 'none')

    def test_effort_cleared_by_empty_string(self):
        # '' clears the stored effort (None would leave it untouched) — the
        # twin of the orchestrator-side test.
        h = self._make_custom(worker_model='gpt-5.6-luna', worker_effort='high')
        resp = self.client.put(
            f'/api/devtools/harnesses/{h.id}/',
            data=_json.dumps({'worker_effort': ''}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertIsNone(resp.json()['worker_effort'])
        h.refresh_from_db()
        self.assertIsNone(h.worker_effort)

    def test_stale_effort_dropped_when_model_changes(self):
        h = self._make_custom(worker_model='gpt-5.6-luna', worker_effort='high')
        # PUT moves the worker to a level-less model (haiku) WITHOUT sending an
        # effort — keeping the stored 'high' would claim a knob the model
        # doesn't have. (A move to opus now KEEPS 'high' — it's on its ladder.)
        resp = self.client.put(
            f'/api/devtools/harnesses/{h.id}/',
            data=_json.dumps({'worker_model': 'claude-haiku-4-5-20251001'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        h.refresh_from_db()
        self.assertIsNone(h.worker_effort)

    def test_harness_config_carries_efforts(self):
        from ..api import _harness_config

        h = self._make_custom(
            worker_model='gpt-5.6-luna',
            worker_effort='low',
            review_model='gpt-5.6-terra',
            review_effort='xhigh',
        )
        self.project.harness = h
        self.project.save()
        cfg = _harness_config(self.project)
        self.assertEqual((cfg['worker_effort'], cfg['review_effort']), ('low', 'xhigh'))
        # The claude builtin carries the 0086 defaults: medium worker, high review (both on
        # the models' catalog ladders).
        self.project.harness_id = 'claude'
        self.project.save()
        cfg = _harness_config(self.project)
        self.assertEqual(cfg['worker_effort'], 'medium')
        self.assertEqual(cfg['review_effort'], 'high')

    # ── chat effort (FB-19 round 2) ──────────────────────────────────────────
    def test_chat_off_ladder_effort_is_a_400_before_any_row(self):
        """An off-ladder chat effort must 400 BEFORE any conversation/message
        row is written or any Anthropic call is made (mirror of the model
        guard). 'turbo' is on nobody's ladder; haiku has no ladder at all."""

        for payload in (
            {'message': 'hi', 'model': 'claude-opus-4-8', 'effort': 'turbo'},
            {'message': 'hi', 'model': 'claude-haiku-4-5-20251001', 'effort': 'high'},
        ):
            resp = self.client.post(
                f'/api/devtools/chat/stream/?project_id={self.project.id}',
                data=_json.dumps(payload),
                content_type='application/json',
            )
            self.assertEqual(resp.status_code, 400, resp.content)
            self.assertIn('effort', resp.json()['detail'])
        self.assertEqual(DevToolsConversation.objects.filter(project=self.project).count(), 0)

    def test_chat_stream_off_ladder_effort_is_a_400_before_the_stream(self):
        resp = self.client.post(
            f'/api/devtools/chat/stream/?project_id={self.project.id}',
            data=_json.dumps({'message': 'hi', 'model': 'claude-opus-4-8', 'effort': 'turbo'}),
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertIn('effort', resp.json()['detail'])

    def test_stale_effort_dropped_at_claim(self):
        """The claim path re-checks stored efforts against the CURRENT catalog —
        an effort a catalog release removed is dropped at the source, never
        shipped to the runner."""
        from ..api import _harness_config

        h = self._make_custom(
            worker_model='gpt-5.6-luna',
            worker_effort='low',
            review_model='gpt-5.6-terra',
            review_effort='xhigh',
        )
        # Simulate the catalog release: write around the API's own write-time
        # validation, exactly what a removed level leaves behind in the DB.
        DevToolsHarness.objects.filter(pk=h.id).update(worker_effort='retired-level')
        h.refresh_from_db()
        self.project.harness = h
        self.project.save()
        cfg = _harness_config(self.project)
        self.assertIsNone(cfg['worker_effort'])
        self.assertEqual(cfg['review_effort'], 'xhigh')

    # ── cross-vendor built-ins (0086) ────────────────────────────────────────
    def test_cross_harness_config_ships_the_mixed_ids_raw(self):
        """Cloud has no per-vendor re-resolution — the seeded columns ARE what
        the runner receives. A cross builtin must therefore arrive with its
        mixed vendors intact: Claude writes, the foreign vendor reviews, and
        the auditor pin keeps the whole-repo scan on Claude (an unpinned
        auditor follows the REVIEW model's provider at scan claim)."""
        from ..api import _harness_config

        self.project.harness = DevToolsHarness.objects.get(id='claude_codex_gemini')
        self.project.save()
        cfg = _harness_config(self.project)
        self.assertEqual(cfg['worker_model'], 'claude-sonnet-4-6')
        self.assertEqual(cfg['review_model'], 'gpt-5.6-sol')
        self.assertEqual(
            cfg['agent_models'],
            {
                'sherlock': 'gemini-3.6-flash',
                'bughunter': 'gpt-5.6-terra',
                'architect': 'claude-opus-4-8',
                'auditor': 'claude-sonnet-4-6',
            },
        )
        self.assertEqual((cfg['worker_effort'], cfg['review_effort']), ('medium', 'high'))
        # claude_gemini: worker effort rides Sonnet's ladder, but the Gemini
        # review model has no ladder → NULL, never an undeliverable flag.
        self.project.harness = DevToolsHarness.objects.get(id='claude_gemini')
        self.project.save()
        cfg = _harness_config(self.project)
        self.assertEqual(cfg['review_model'], 'gemini-3.1-pro-preview')
        self.assertEqual(cfg['worker_effort'], 'medium')
        self.assertIsNone(cfg['review_effort'])

    def test_cross_harness_providers_feed_the_credential_gate(self):
        """_harness_providers is the credential gate's input: a cross harness
        must demand a credential per vendor it bills to, not just the worker's."""
        from ..api import _harness_providers

        self.project.harness = DevToolsHarness.objects.get(id='claude_codex')
        self.project.save()
        self.assertEqual(_harness_providers(self.project), {'anthropic', 'openai'})
        self.project.harness = DevToolsHarness.objects.get(id='claude_codex_gemini')
        self.project.save()
        self.assertEqual(_harness_providers(self.project), {'anthropic', 'openai', 'google'})
