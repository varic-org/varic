"""A signed-in MCP connection (`public_config.auth == 'oauth'`) at the resolver.

Run from services/:
    python -m unittest credentials_core.tests.test_sources_oauth -v

The resolver turns the stored access token into the one header the wire needs, so the client
in llm_core sees headers and nothing else. A signed-in row that cannot be offered is NAMED
with the sentence that tells a person what to do about it.
"""

import unittest

from credentials_core import GRANT_EXPIRED, PUBLIC_CONFIG_KEYS
from credentials_core.provenance import AUTH, OAUTH
from credentials_core.sources import CONNECTOR_LEFT, RENEW_FAILED, resolve_sources

_URL = 'https://mcp.sentry.dev/mcp'


def _row(**kw):
    kw.setdefault('id', 7)
    kw.setdefault('name', 'Sentry')
    kw.setdefault('integration', 'http')
    cfg = {
        'transport': 'http',
        'url': _URL,
        AUTH: 'oauth',
        OAUTH: {'issuer': 'https://mcp.sentry.dev', 'connected_by_id': 3,
                'connected_by_name': 'Asha'},
    }  # fmt: skip
    cfg.update(kw.pop('cfg', {}))
    kw.setdefault('public_config', cfg)
    kw.setdefault('enabled', True)
    kw.setdefault(
        'secret_config',
        {OAUTH: {'access_token': 'acc-1', 'refresh_token': 'ref-1', 'expires_at': 9e9}},
    )
    return kw


class TheOAuthBranch(unittest.TestCase):
    def test_the_access_token_travels_as_a_bearer_header(self):
        sources, unreached = resolve_sources([_row()], 'cloud')
        self.assertEqual(unreached, [])
        self.assertEqual(
            sources[0]['auth'], {'mode': 'oauth', 'headers': {'Authorization': 'Bearer acc-1'}}
        )

    def test_a_pasted_header_never_rides_beside_the_sign_in(self):
        row = _row()
        row['secret_config']['headers'] = '{"Authorization": "Sentry-Bearer old"}'
        sources, _ = resolve_sources([row], 'cloud')
        self.assertEqual(sources[0]['auth']['headers'], {'Authorization': 'Bearer acc-1'})

    def test_nobody_signed_in_is_named(self):
        sources, unreached = resolve_sources([_row(secret_config={})], 'cloud')
        self.assertEqual(sources, [])
        self.assertEqual(
            unreached,
            [
                {
                    'name': 'Sentry',
                    'reason': 'nobody has signed in — connect it in Integrations',
                    'id': '7',
                }
            ],
        )

    def test_an_expired_sign_in_names_who_signed_in(self):
        row = _row(cfg={GRANT_EXPIRED: True}, secret_config={})
        sources, unreached = resolve_sources([row], 'cloud')
        self.assertEqual(sources, [])
        self.assertEqual(
            unreached,
            [
                {
                    'name': 'Sentry',
                    'reason': 'Asha’s sign-in expired — reconnect it in Integrations',
                    'id': '7',
                }
            ],
        )

    def test_an_expired_sign_in_with_no_name_on_record_still_reads(self):
        row = _row(cfg={GRANT_EXPIRED: True, OAUTH: {}}, secret_config={})
        _sources, unreached = resolve_sources([row], 'cloud')
        self.assertEqual(
            unreached[0]['reason'], 'the sign-in expired — reconnect it in Integrations'
        )

    def test_a_renewal_that_could_not_reach_the_server_is_named(self):
        _sources, unreached = resolve_sources([{**_row(), RENEW_FAILED: True}], 'cloud')
        self.assertEqual(
            unreached,
            [{'name': 'Sentry', 'reason': 'couldn’t reach Sentry to renew the sign-in', 'id': '7'}],
        )

    def test_a_grant_whose_signer_left_is_named_with_who(self):
        sources, unreached = resolve_sources([{**_row(), CONNECTOR_LEFT: True}], 'cloud')
        self.assertEqual(sources, [])
        reason = 'Asha is no longer on this project — reconnect it in Integrations'
        self.assertEqual(unreached, [{'name': 'Sentry', 'reason': reason, 'id': '7'}])

    def test_a_turned_off_or_deselected_row_says_nothing_about_its_sign_in(self):
        _s, unreached = resolve_sources([_row(enabled=False, secret_config={})], 'cloud')
        self.assertEqual(unreached, [{'name': 'Sentry', 'reason': 'turned off in Integrations'}])
        _s, unreached = resolve_sources([{**_row(), RENEW_FAILED: True}], 'cloud', selected=set())
        self.assertEqual(unreached, [])

    def test_a_headers_row_is_untouched(self):
        row = _row(
            public_config={'transport': 'http', 'url': _URL, AUTH: 'headers'},
            secret_config={'headers': '{"Authorization": "Sentry-Bearer t"}'},
        )
        sources, _ = resolve_sources([row], 'cloud')
        self.assertEqual(
            sources[0]['auth'], {'mode': 'headers', 'headers': {'Authorization': 'Sentry-Bearer t'}}
        )


class TheKeysSurviveAnEdit(unittest.TestCase):
    def test_auth_and_oauth_are_reserved(self):
        self.assertIn(AUTH, PUBLIC_CONFIG_KEYS)
        self.assertIn(OAUTH, PUBLIC_CONFIG_KEYS)


if __name__ == '__main__':
    unittest.main()
