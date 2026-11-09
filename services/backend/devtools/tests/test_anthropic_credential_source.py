"""Which Anthropic credential a turn would spend, named for a failure message.

`_resolve_anthropic_key` checks a key is PRESENT, never that it WORKS — and it cannot,
without spending a vendor round trip on every turn. So a revoked key sails past the guard
and dies at the vendor, surfacing "API key is invalid.", which does not say WHICH of the two
rungs produced it (2026-09-24 — a revoked platform key behind two projects that had no
credential of their own).

The label is a SEPARATE function on purpose. Folding it into the resolver as a second return
value moved the chat stream off a seam four test modules patch, and 400'd the attachment
route — caught by CI on PR #781, not by me. A string that only decorates an error must not
be able to create one.

Run: infra/scripts/backend_tests.sh devtools.tests.test_anthropic_credential_source
"""

import os
from unittest import mock

from django.contrib.auth.models import User
from django.test import TestCase
from ninja.errors import HttpError

from devtools import api
from devtools.api import credential_source
from devtools.models import Project


class AnthropicCredentialSourceTest(TestCase):
    def setUp(self):
        self.user = User.objects.create(username='cred-source-user')
        self.project = Project.objects.create(
            owner=self.user, name='cred-source', execution_mode='cloud'
        )

    def test_a_project_s_OWN_credential_is_named_as_the_project_s(self):
        with mock.patch.object(credential_source, 'anthropic_key_for', return_value='sk-ant-p'):
            with mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-platform'}):
                source = api._anthropic_source(self.project)
        self.assertIn('this project has connected', source)

    def test_a_key_in_the_environment_is_no_source_at_all(self):
        """R577: there is no second rung. The operator's key never pays, so it is never named."""
        with mock.patch.object(credential_source, 'anthropic_key_for', return_value=None):
            with mock.patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-platform'}):
                self.assertEqual(api._anthropic_source(self.project), '')
                with self.assertRaises(HttpError):
                    api._resolve_anthropic_key(self.project)

    def test_with_NO_credential_the_label_is_empty_and_never_raises(self):
        """The label must not create a failure. That case is the resolver's own clean 400,
        which happens first and says something more useful."""
        with mock.patch.object(credential_source, 'anthropic_key_for', return_value=None):
            with mock.patch.dict(os.environ, {}, clear=True):
                self.assertEqual(api._anthropic_source(self.project), '')

    def test_the_resolver_SEAM_is_untouched(self):
        """THE REGRESSION THIS FILE EXISTS FOR. `devtools.api._resolve_anthropic_key` is
        patched by four test modules; the key path must stay exactly what it was."""
        with mock.patch.object(api, 'anthropic_key_for', return_value='sk-ant-project'):
            self.assertEqual(api._resolve_anthropic_key(self.project), 'sk-ant-project')

    def test_the_resolver_still_400s_when_there_is_nothing_at_all(self):
        from ninja.errors import HttpError

        with mock.patch.object(api, 'anthropic_key_for', return_value=None):
            with mock.patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(HttpError) as caught:
                    api._resolve_anthropic_key(self.project)
        self.assertEqual(caught.exception.status_code, 400)
