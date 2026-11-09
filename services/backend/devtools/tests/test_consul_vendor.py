"""The council's DARK vendor transport (ONE_MODEL_LAYER_PLAN P3b, route B).

The council is loop-free — six votes plus one synthesis, all plain completions — so a
pinned project can be served through `llm_core.providers.vendor_complete` instead of being
refused. Two keys gate the branch, both dark by default: the vendor must be in
`VARIC_HTTP_PROVIDERS` (proven wire path) AND 'consul' in `VARIC_HTTP_SURFACES`.
Until BOTH are lit, a pinned project gets today's refusal byte-for-byte — that
sentence is asserted verbatim here, so the mutation "skip one of the two checks"
fails a test instead of quietly widening the launch.

The core's behavior is untouched by the swap: these tests drive the REAL
`llm_core.consul` (convene, run_votes, absence_notice) and fake only the vendor wire —
a `VendorRefused` on one vote must land in the code-emitted partial-loss disclosure,
naming the voice.

DB-GATED: Django TestCases needing the Postgres `db` host (docker compose).
Run: infra/scripts/backend_tests.sh devtools.tests.test_consul_vendor
"""

import os
from unittest.mock import patch

from llm_core import consul, vendor_complete

# `api` FIRST and in this one statement — see test_consul's import note.
from .. import api, model_catalog_gen  # noqa: F401  (api is imported for ORDER, see above)
from ..api import consul as api_consul  # noqa: F401
from ..models import ProjectCredential
from .test_consul import _Base, _seen

_REFUSAL = (
    'This project is set up for Google, and only Anthropic can run consul — '
    'it would spend a credential this project was not set up with. '
    'Use the desktop app, or unpin the project.'
)


def _lit(providers='', surfaces=''):
    """Pin both dark-launch env keys for one test — ''/'' is the shipped default."""
    return patch.dict(
        os.environ, {'VARIC_HTTP_PROVIDERS': providers, 'VARIC_HTTP_SURFACES': surfaces}
    )


def _answer(provider, model, api_key, prompt, *, system='', max_tokens=1024, **kw):
    return vendor_complete.CompletionResult('Verdict: proceed\nAnalysis: looks fine', model)


class _VendorBase(_Base):
    def setUp(self):
        super().setUp()
        self._pin('google')
        cred = ProjectCredential.objects.create(project=self.project)
        cred.extra_provider_keys = {'google': 'g-key'}
        cred.save()

    def _run(self, side_effect):
        """POST with the vendor wire faked and the Anthropic key resolver watched.

        `self.key` is the patched `api._resolve_anthropic_key` — a vendor council
        that touches it is spending the wrong credential."""
        with (
            patch('llm_core.providers.vendor_complete.complete', side_effect=side_effect) as done,
            patch('devtools.api._resolve_anthropic_key', return_value='sk-test') as key,
        ):
            self.key = key
            resp = self._post()
            text = (
                b''.join(resp.streaming_content).decode()
                if getattr(resp, 'streaming', False)
                else resp.content.decode()
            )
        return resp, done, text


class DarkByDefaultTests(_VendorBase):
    """Not lit → today's refusal, byte-identical, and nothing spent anywhere."""

    def test_default_refusal_is_byte_identical_and_spends_nothing(self):
        with _lit('', ''):
            resp, done, _text = self._run(_answer)
        self.assertEqual(resp.status_code, 400, _seen(resp))
        self.assertEqual(resp.json().get('detail'), _REFUSAL)
        done.assert_not_called()
        self.key.assert_not_called()

    def test_a_lit_surface_alone_does_not_open_the_branch(self):
        """The pin∈enabled_providers check must hold on its own: surface lit, vendor
        dark → the same refusal. This is the test the mutation-check bends."""
        with _lit('', 'consul'):
            resp, done, _text = self._run(_answer)
        self.assertEqual(resp.status_code, 400, _seen(resp))
        self.assertEqual(resp.json().get('detail'), _REFUSAL)
        done.assert_not_called()

    def test_a_lit_vendor_alone_does_not_open_the_branch(self):
        """The second key: a proven vendor whose consul surface is not switched on
        still refuses — enabled_providers answers vendors, http_surfaces answers
        surfaces, and each must hold alone."""
        with _lit('google', ''):
            resp, done, _text = self._run(_answer)
        self.assertEqual(resp.status_code, 400, _seen(resp))
        self.assertEqual(resp.json().get('detail'), _REFUSAL)
        done.assert_not_called()


class LitCouncilTests(_VendorBase):
    """Both keys lit → the full council runs on the vendor wire, Anthropic untouched."""

    def test_a_full_council_is_seven_vendor_calls_and_the_synthesis_hears_all_six(self):
        with _lit('google', 'consul'):
            resp, done, text = self._run(_answer)
        self.assertEqual(resp.status_code, 200, _seen(resp))
        self.assertEqual(done.call_count, len(consul.ROSTER) + 1)  # 6 votes + 1 synthesis
        self.key.assert_not_called()

        model = model_catalog_gen.model_for_tier('mid', 'google')
        syntheses = []
        for call in done.call_args_list:
            provider, called_model, key, prompt = call.args
            self.assertEqual(provider, 'google')
            self.assertEqual(called_model, model)  # 'mid' at BOTH call sites
            self.assertEqual(key, 'g-key')
            if call.kwargs['system'] == consul.SYNTHESIS_SYSTEM:
                syntheses.append(call)
                self.assertEqual(call.kwargs['max_tokens'], 4096)
            else:
                self.assertEqual(call.kwargs['max_tokens'], 1024)

        self.assertEqual(len(syntheses), 1)
        synthesis_prompt = syntheses[0].args[3]
        for persona, _role in consul.ROSTER:
            self.assertIn(f'=== {persona.upper()}', synthesis_prompt)
        self.assertIn('"type": "done"', text)
        self.assertNotIn('could not be convened', text)

    def test_one_refused_vote_becomes_the_partial_loss_disclosure_naming_the_voice(self):
        """A VendorRefused on ONE vote is a degraded council, not a dead one — the
        real core drops the voice into no_answer and the CODE-emitted notice names
        it, while the synthesis hears the other five."""

        def _bughunter_refused(provider, model, api_key, prompt, *, system='', **kw):
            if 'analysis as bughunter' in prompt:
                raise vendor_complete.VendorRefused(
                    'google', 'Google is rate-limiting this key — retry shortly.'
                )
            return _answer(provider, model, api_key, prompt, system=system, **kw)

        with _lit('google', 'consul'):
            resp, done, text = self._run(_bughunter_refused)
        self.assertEqual(resp.status_code, 200, _seen(resp))
        self.assertIn('bughunter', text)
        self.assertIn('could not be convened', text)
        self.assertIn('did not answer', text)

        synthesis_prompt = next(
            call.args[3]
            for call in done.call_args_list
            if call.kwargs['system'] == consul.SYNTHESIS_SYSTEM
        )
        self.assertNotIn('=== BUGHUNTER', synthesis_prompt)
        # All six votes were still attempted, plus the synthesis — one refusal must
        # not sink the other five.
        self.assertEqual(done.call_count, len(consul.ROSTER) + 1)

    def test_a_missing_vendor_key_is_a_real_400_before_the_stream_opens(self):
        """No env fallback and no borrowing: the project's own key or a named refusal,
        resolved pre-stream so it is an HTTP status, not a mid-stream crash."""
        cred = self.project.credential
        cred.extra_provider_keys = {}
        cred.save()
        with _lit('google', 'consul'):
            resp, done, _text = self._run(_answer)
        self.assertEqual(resp.status_code, 400, _seen(resp))
        detail = resp.json().get('detail', '')
        self.assertIn('Google credential', detail)
        done.assert_not_called()
        self.key.assert_not_called()
