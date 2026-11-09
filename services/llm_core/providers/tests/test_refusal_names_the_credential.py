"""A rejected credential says WHICH credential was rejected.

Anthropic's own sentence for a dead key is "API key is invalid." It is true, and it is
useless: identical whether the key came from the project's own connection or from the
deployment-wide fallback behind it. On 2026-09-24 a revoked PLATFORM key sat behind two
projects that had no credential of their own, and every chat turn died with that sentence
and nothing else — the diagnosis took an afternoon and a reader of the chat card could not
have made it at all.

So `refuse_sdk` takes an optional `source` naming the credential actually spent. A caller
that knows passes it; a caller that does not is unchanged, which is what keeps this from
being a flag day across ten call sites.

Run: python -m pytest services/llm_core/providers/tests/test_refusal_names_the_credential.py
"""

import unittest

from llm_core.providers.base import refuse_sdk


class _Body(dict):
    pass


class FakeStatusError(Exception):
    """Shaped like `anthropic.APIStatusError` in the three attributes refuse_sdk reads."""

    def __init__(self, status_code, type_=None, message=''):
        super().__init__(message)
        self.status_code = status_code
        self.type = type_
        self.body = _Body(error={'message': message}) if message else None


def _anthropic_module_present():
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


@unittest.skipUnless(_anthropic_module_present(), 'anthropic SDK not installed on this host')
class RefusalNamesTheCredentialTest(unittest.TestCase):
    def _auth_error(self):
        import anthropic

        # The real exception type, because refuse_sdk isinstance-checks it — a stand-in
        # would make every assertion below pass against a function that named nothing.
        return anthropic.APIStatusError(
            'API key is invalid.',
            response=_FakeResponse(401),
            body={
                'type': 'error',
                'error': {'type': 'authentication_error', 'message': 'API key is invalid.'},
            },
        )

    def test_without_a_source_the_sentence_is_the_one_it_always_was(self):
        refusal = refuse_sdk('anthropic', self._auth_error())
        self.assertIsNotNone(refusal, 'a 401 must still be a NAMED refusal')
        self.assertIn('reconnect', str(refusal).lower())

    def test_a_project_credential_is_named_as_the_project_s_own(self):
        refusal = refuse_sdk(
            'anthropic', self._auth_error(), source='the Anthropic key this project has connected'
        )
        self.assertIn('this project has connected', str(refusal))

    def test_the_platform_fallback_says_the_project_has_none_of_its_own(self):
        source = (
            'the shared Anthropic key this deployment falls back to — this project has no '
            'Anthropic credential of its own'
        )
        refusal = refuse_sdk('anthropic', self._auth_error(), source=source)
        text = str(refusal)
        self.assertIn('falls back to', text)
        self.assertIn('no Anthropic credential of its own', text)

    def test_the_vendor_s_own_useless_sentence_never_survives(self):
        """The whole point: 'API key is invalid.' must not be what a person reads."""
        refusal = refuse_sdk(
            'anthropic', self._auth_error(), source='the Anthropic key this project has connected'
        )
        self.assertNotIn('API key is invalid', str(refusal))

    def test_source_changes_nothing_for_a_refusal_that_is_not_about_auth(self):
        """A rate limit is not a credential problem — naming one there would mislead."""
        import anthropic

        exc = anthropic.APIStatusError(
            'slow down',
            response=_FakeResponse(429),
            body={'type': 'error', 'error': {'type': 'rate_limit_error', 'message': 'slow down'}},
        )
        refusal = refuse_sdk('anthropic', exc, source='the Anthropic key this project connected')
        self.assertIsNotNone(refusal)
        self.assertNotIn('this project connected', str(refusal))
        self.assertIn('rate-limiting', str(refusal))

    def test_an_unnameable_error_is_still_None_with_a_source(self):
        """`source` must not tempt the namer into guessing — a 500 stays unnamed."""
        import anthropic

        exc = anthropic.APIStatusError(
            'boom', response=_FakeResponse(500), body={'type': 'error', 'error': {}}
        )
        self.assertIsNone(refuse_sdk('anthropic', exc, source='the key this project connected'))


class _FakeResponse:
    """The two attributes the SDK's APIStatusError reads off a response."""

    def __init__(self, status_code):
        self.status_code = status_code
        self.headers = {}
        self.request = None


if __name__ == '__main__':
    unittest.main()
