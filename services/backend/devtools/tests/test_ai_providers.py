"""Settings → AI providers, on cloud: key endings and Check now.

infra/scripts/backend_tests.sh devtools.tests.test_ai_providers
"""

import json
from unittest.mock import patch

from credentials_core import vendor_keys

from .test_credwrite import ANTH_KEY, _Base

OR_KEY = 'sk-or-v1-typed-by-the-user-91cd'
WORKS = {'ok': True, 'at': '2026-09-25T10:00:00Z', 'error': ''}


class AiProvidersCloudTests(_Base):
    def setUp(self):
        super().setUp()
        # A gateway's key is asked of the gateway at save (`test_provider_keys`): no network here.
        asked = patch('devtools.workspace_keys.vendor_keys.check', return_value=WORKS)
        asked.start()
        self.addCleanup(asked.stop)

    def _check(self, vendor):
        return self.client.post(
            f'/api/devtools/projects/{self.project.id}/credentials/check/',
            data={'vendor': vendor},
            content_type='application/json',
        )

    def test_status_shows_endings_never_keys(self):
        body = self._put(anthropic_key=ANTH_KEY, provider_keys={'openrouter': OR_KEY}).json()
        self.assertEqual(
            body['key_tails'], {'anthropic': 'sk-ant-…user', 'openrouter': 'sk-or-…91cd'}
        )
        self.assertNotIn('typed-by-the-user', json.dumps(body))

    def test_check_now_asks_the_vendor_and_keeps_the_answer(self):
        self._put(provider_keys={'openrouter': OR_KEY})
        with patch.object(vendor_keys, 'check', return_value=WORKS) as check:
            body = self._check('openrouter').json()
        check.assert_called_once_with('openrouter', OR_KEY)
        self.assertEqual(body['provider_checks'], {'openrouter': WORKS})
        again = self.client.get(f'/api/devtools/projects/{self.project.id}/credentials/').json()
        self.assertEqual(again['provider_checks'], {'openrouter': WORKS})
        self._put(anthropic_key=ANTH_KEY)  # another vendor's key leaves this stamp alone
        removed = self._put(provider_keys={'openrouter': ''}).json()
        self.assertEqual(removed['provider_checks'], {})  # no key, no verdict about it

    def test_nothing_to_check_and_unknown_vendors_are_refused(self):
        self.assertEqual(self._check('google').status_code, 404)
        self.assertEqual(self._check('slack').status_code, 422)
