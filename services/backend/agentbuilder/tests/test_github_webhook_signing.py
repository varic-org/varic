"""The GitHub webhook's signing contract, which used to be an honour system.

An inbound webhook starts a workflow run and a run spends the operator's LLM budget, so
an unsigned one is an anonymous spend trigger. The endpoint used to accept exactly that:
with VARIC_GITHUB_WEBHOOK_SECRET unset it printed a warning and ran the payload anyway.
The variable appeared in no example env file, so "unset" was the default state of every
deployment that had not been told about it.

The Slack sibling had the right posture all along — `test_slack_webhook.py`'s
`test_missing_secret_is_503` — and these tests hold the GitHub edge to the same one.
"""

import hashlib
import hmac
import json
import os
from unittest.mock import patch

from django.test import Client, SimpleTestCase, TestCase

# Via api_workflow, not api_workflow_github: importing the submodule first trips the
# package's circular import (api_workflow imports names back out of it). api_workflow
# re-exports _verify_github_sig for exactly this reason.
from agentbuilder import api_workflow as aw

_verify_github_sig = aw._verify_github_sig

SECRET = 'shhh-webhook-secret'
URL = '/api/agent/workflow/webhook/github/'


def _sign(body: bytes, secret: str = SECRET) -> str:
    return 'sha256=' + hmac.new(secret.encode(), msg=body, digestmod=hashlib.sha256).hexdigest()


class SignatureHelper(SimpleTestCase):
    def test_valid(self):
        body = b'{"a":1}'
        self.assertTrue(_verify_github_sig(body, _sign(body), SECRET))

    def test_tampered_body_fails(self):
        self.assertFalse(_verify_github_sig(b'{"a":2}', _sign(b'{"a":1}'), SECRET))

    def test_wrong_secret_fails(self):
        body = b'{"a":1}'
        self.assertFalse(_verify_github_sig(body, _sign(body, 'other'), SECRET))

    def test_unprefixed_header_fails(self):
        # A bare hex digest with no 'sha256=' must not be compared leniently.
        body = b'{"a":1}'
        self.assertFalse(_verify_github_sig(body, _sign(body).removeprefix('sha256='), SECRET))


class WebhookSigning(TestCase):
    def setUp(self):
        self.client = Client()
        self.body = json.dumps(
            {'action': 'opened', 'repository': {'full_name': 'octocat/hello'}}
        ).encode()

    def _post(self, **headers):
        return self.client.post(URL, data=self.body, content_type='application/json', **headers)

    def test_missing_secret_is_503(self):
        with patch.dict('os.environ', {}, clear=False):
            os.environ.pop('VARIC_GITHUB_WEBHOOK_SECRET', None)
            resp = self._post(HTTP_X_GITHUB_EVENT='pull_request')
        self.assertEqual(resp.status_code, 503)

    def test_empty_secret_is_503(self):
        # The state `.env.prod.example` actually ships. An empty string is "unset" for a
        # fail-closed secret, and it is the one configuration this repository distributes,
        # so it is pinned rather than left to `if not secret` being read charitably.
        with patch.dict('os.environ', {'VARIC_GITHUB_WEBHOOK_SECRET': ''}):
            resp = self._post(HTTP_X_GITHUB_EVENT='pull_request')
        self.assertEqual(resp.status_code, 503)

    def test_missing_secret_refuses_before_doing_any_work(self):
        # Fail closed means fail FIRST. Asserted by consequence, not by status code alone:
        # unparseable junk still 503s (so nothing read the body), and no run is enqueued.
        with patch('agentbuilder.tasks.run_workflow_task.delay') as delay:
            with patch.dict('os.environ', {}, clear=False):
                os.environ.pop('VARIC_GITHUB_WEBHOOK_SECRET', None)
                resp = self.client.post(
                    URL, data=b'not json at all', content_type='application/json'
                )
            self.assertEqual(resp.status_code, 503)
            delay.assert_not_called()

    def test_bad_signature_is_401(self):
        with patch.dict('os.environ', {'VARIC_GITHUB_WEBHOOK_SECRET': SECRET}):
            resp = self._post(
                HTTP_X_GITHUB_EVENT='pull_request',
                HTTP_X_HUB_SIGNATURE_256='sha256=deadbeef',
            )
        self.assertEqual(resp.status_code, 401)

    def test_absent_signature_header_is_401(self):
        with patch.dict('os.environ', {'VARIC_GITHUB_WEBHOOK_SECRET': SECRET}):
            resp = self._post(HTTP_X_GITHUB_EVENT='pull_request')
        self.assertEqual(resp.status_code, 401)

    def test_signed_request_is_admitted(self):
        # Past the signing gate. No project owns octocat/hello, so this resolves to the
        # endpoint's own no-match answer rather than 401/503 — that is the assertion.
        with patch.dict('os.environ', {'VARIC_GITHUB_WEBHOOK_SECRET': SECRET}):
            resp = self._post(
                HTTP_X_GITHUB_EVENT='pull_request',
                HTTP_X_HUB_SIGNATURE_256=_sign(self.body),
            )
        self.assertEqual(resp.status_code, 200)

    def test_signed_non_pr_event_is_ignored_not_rejected(self):
        with patch.dict('os.environ', {'VARIC_GITHUB_WEBHOOK_SECRET': SECRET}):
            resp = self._post(
                HTTP_X_GITHUB_EVENT='push',
                HTTP_X_HUB_SIGNATURE_256=_sign(self.body),
            )
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json().get('ignored'), 'not a pull_request event')
