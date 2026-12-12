"""What the dial client says about itself, and what a sign-in challenge reads as.

Run from services/:
    python -m unittest llm_core.sources.tests.test_mcp_sdk_oauth -v
"""

import asyncio
import unittest

import httpx

from ..mcp_sdk import USER_AGENT, _default_client, describe

_CHALLENGE = (
    'Bearer realm="OAuth", '
    'resource_metadata="https://mcp.sentry.dev/.well-known/oauth-protected-resource/mcp"'
)


def _status(code, headers=None):
    request = httpx.Request('POST', 'https://mcp.sentry.dev/mcp')
    response = httpx.Response(code, headers=headers or {}, request=request)
    return httpx.HTTPStatusError('x', request=request, response=response)


class TheDialClientNamesVaric(unittest.TestCase):
    """Cloudflare in front of mcp.sentry.dev 403s `Python-urllib/3.x`; a named UA passes."""

    def _ua(self, **kw):
        async def go():
            async with _default_client(headers={'Authorization': 'Bearer t'}, **kw) as client:
                return client.headers['user-agent'], client.headers['authorization']

        return asyncio.run(go())

    def test_unpinned(self):
        self.assertEqual(self._ua(), (USER_AGENT, 'Bearer t'))

    def test_pinned(self):
        self.assertEqual(
            self._ua(pin=('mcp.sentry.dev', '93.184.216.34')), (USER_AGENT, 'Bearer t')
        )

    def test_no_row_headers_still_names_varic(self):
        async def go():
            async with _default_client() as client:
                return client.headers['user-agent']

        self.assertEqual(asyncio.run(go()), USER_AGENT)

    def test_the_name_is_varics(self):
        self.assertTrue(USER_AGENT.startswith('varic'))


class ASignInChallenge(unittest.TestCase):
    def test_a_401_naming_resource_metadata_asks_for_a_sign_in(self):
        got = describe(_status(401, {'WWW-Authenticate': _CHALLENGE}))
        self.assertEqual(got, 'it needs a sign-in — connect it in Integrations')

    def test_a_plain_401_still_blames_the_stored_credential(self):
        self.assertEqual(describe(_status(401)), 'rejected the stored credential (401)')
        self.assertEqual(
            describe(_status(401, {'WWW-Authenticate': 'Bearer realm="x"'})),
            'rejected the stored credential (401)',
        )

    def test_a_401_to_a_stored_credential_blames_it_even_with_a_challenge(self):
        got = describe(_status(401, {'WWW-Authenticate': _CHALLENGE}), credentialed=True)
        self.assertEqual(got, 'rejected the stored credential (401)')

    def test_the_session_says_whether_it_sent_a_credential(self):
        """The row's stored headers decide: none sent → sign in; one sent → it was refused."""
        from ..mcp_sdk import McpSession, SourceDown

        def refusing(**_kw):
            def handler(request):
                return httpx.Response(401, headers={'WWW-Authenticate': _CHALLENGE})

            return httpx.AsyncClient(
                transport=httpx.MockTransport(handler), headers=_kw.get('headers')
            )

        async def reason(auth):
            session = McpSession('s', 'https://mcp.sentry.dev/mcp', auth=auth,
                                 httpx_client_factory=refusing)  # fmt: skip
            with self.assertRaises(SourceDown) as got:
                await session.open()
            return str(got.exception)

        self.assertEqual(
            asyncio.run(reason(None)), 'it needs a sign-in — connect it in Integrations'
        )
        self.assertEqual(asyncio.run(reason({'headers': {'X-Api-Key': 'k'}})),
                         'rejected the stored credential (401)')  # fmt: skip

    def test_inside_an_exception_group(self):
        exc = ExceptionGroup('tg', [_status(401, {'WWW-Authenticate': _CHALLENGE})])
        self.assertEqual(describe(exc), 'it needs a sign-in — connect it in Integrations')


if __name__ == '__main__':
    unittest.main()
