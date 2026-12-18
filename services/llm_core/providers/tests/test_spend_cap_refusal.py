"""Varic's relay refusing a job over its spend cap is told as that, never as a dead key.

Live, 2026-12-18: a setup run on the user's own Anthropic key hit the relay's $25 job cap, the
relay answered 403, the Claude CLI read the 403 as `authentication_failed`, and the person was
told "Anthropic rejected this credential — reconnect the Anthropic key". The relay's error
carries `SPEND_CAP` in its type and message; every reader names it from that code.

Run: cd services && python3 -m unittest llm_core.providers.tests.test_spend_cap_refusal -v
"""

import unittest

from llm_core.providers import base
from llm_core.providers.refusal import SPEND_CAP

from .test_refusal_classes import _ANTHROPIC, _refused

RELAY_SAID = (
    'This job reached its Varic spend cap ($25), so it stopped. Nothing is wrong with your'
    f' key. ({SPEND_CAP})'
)
#: What the Claude CLI hands back for the relay's 403: its own auth prefix, then the message.
CLI_SAID = f'Failed to authenticate. API Error: 403 {RELAY_SAID}'
SAID = base._SDK_REFUSALS['spend_cap']


class TheCliPath(unittest.TestCase):
    def test_a_capped_403_the_cli_calls_an_auth_failure_is_the_spend_cap(self):
        kind = base.refusal_kind('authentication_error', 403, CLI_SAID)
        self.assertEqual(kind, 'spend_cap')

    def test_a_real_dead_key_is_still_a_dead_key(self):
        said = 'Failed to authenticate. API Error: 401 invalid x-api-key'
        self.assertEqual(
            base.refusal_kind('authentication_error', 401, said), 'authentication_error'
        )

    def test_the_sentence_says_the_key_is_fine(self):
        self.assertIn('spend limit', SAID)
        self.assertIn('Nothing is wrong with your key', SAID)
        self.assertNotIn('reconnect', SAID.lower())


class TheWirePath(unittest.TestCase):
    def test_the_relays_403_is_the_spend_cap_not_a_permission_refusal(self):
        exc = _refused('anthropic', 403, _ANTHROPIC(RELAY_SAID, type=SPEND_CAP))
        self.assertEqual(str(exc), SAID)

    def test_an_old_relay_without_the_code_is_read_as_before(self):
        exc = _refused('anthropic', 403, _ANTHROPIC('This job reached its spend cap ($25).'))
        self.assertIn('accepted the key but refused this request', str(exc))


if __name__ == '__main__':
    unittest.main()
