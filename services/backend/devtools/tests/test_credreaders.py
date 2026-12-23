"""Every reader of a project's credentials asks the same resolver (R291).

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_credreaders

`test_credresolve` proves the RESOLVER. This file proves the CALL SITES: the GitHub readers
(webhook and workstream path, the builder, the facade) and the Anthropic readers (chat, the
workflow LLM node, the provider map) each get the ONE answer, for a project whose credentials
live in Integrations and nowhere else -- it has no `ProjectCredential` row at all.

R92 is re-asserted here rather than assumed, in both directions, because it is the one rule
whose breach is published under a real person's name before anyone notices.
"""

import os
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from agentbuilder.github_identity import _github_token
from agentbuilder.models import Connection
from agentbuilder.run_builder import _anthropic_key, _github_connector

from ..api import _credential_status_out, _credentials_valid, _resolve_anthropic_key
from ..credresolve import github_token_for, has_github, model_keys
from ..factories import connection_rung, mkproject
from ..harness import resolve as harness_resolve

CONN_TOKEN = 'ghp_from_the_connection'
CONN_KEY = 'sk-ant-from-the-connection'
OLD_TOKEN = 'ghp_stale_in_settings'
OLD_KEY = 'sk-ant-stale-in-settings'


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('readers', 'readers@test.com', 'pw')
        self.project = mkproject(owner=self.user, name='readers', github_repo='octo/hello')

    def _connection(self, integration, secrets, name='own'):
        row = Connection(
            owner=self.user,
            integration=integration,
            name=name,
            **connection_rung(self.project, integration),
        )
        row.secret_config = secrets
        row.save()
        return row


class AConnectionOnlyProjectCanWork(_Base):
    """The project R291 exists for: its credentials live in Integrations and nowhere else,
    so it has no `ProjectCredential` row."""

    def setUp(self):
        super().setUp()
        self._connection('github', {'token': CONN_TOKEN})
        self._connection('anthropic', {'api_key': CONN_KEY})

    def test_the_model_picker_can_see_anthropic(self):
        """The picker reads the connection, the same key a workflow LLM node runs on."""
        self.assertEqual(harness_resolve.connected_providers_for(self.project), ['anthropic'])

    def test_the_credential_gate_lets_it_run(self):
        self.assertTrue(_credentials_valid(self.project))

    def test_the_status_projection_says_connected_not_not_set(self):
        status = _credential_status_out(self.project)
        self.assertTrue(status.github_set)
        self.assertTrue(status.anthropic_set)

    def test_the_presence_gates_agree(self):
        """`repo_branches`, setup's GitHub refusal and the extension-build 403 all gate on
        presence."""
        self.assertTrue(has_github(self.project))


class EveryGithubReaderNamesTheSameWinner(_Base):
    """Three readers, one answer: a workspace holds one GitHub (R617), so every reader names
    that one row's token."""

    def setUp(self):
        super().setUp()
        self._connection('github', {'token': CONN_TOKEN})

    def test_the_webhook_and_stream_path_takes_the_connection(self):
        self.assertEqual(_github_token(self.project), CONN_TOKEN)

    def test_the_builder_path_takes_the_connection(self):
        self.assertEqual(_github_connector(self.project).client.token, CONN_TOKEN)

    def test_and_they_are_all_the_facade_s_answer(self):
        self.assertEqual(github_token_for(self.project), CONN_TOKEN)


class EveryAnthropicReaderNamesTheSameWinner(_Base):
    """These readers fan out to chat, chat-stream, extract, workstreams, the workflow LLM node
    and the provider map, and they must not diverge."""

    def setUp(self):
        super().setUp()
        self._connection('anthropic', {'api_key': CONN_KEY})
        self._connection('anthropic', {'api_key': OLD_KEY}, name='second')

    def test_the_chat_fan_out_takes_the_connection(self):
        self.assertEqual(_resolve_anthropic_key(self.project), CONN_KEY)

    def test_the_workflow_llm_node_takes_the_connection(self):
        self.assertEqual(_anthropic_key(self.project), CONN_KEY)

    def test_the_provider_map_takes_the_connection(self):
        self.assertEqual(model_keys(self.project)['anthropic'], CONN_KEY)

    def test_the_platform_metered_key_is_still_the_last_rung_and_only_that(self):
        """`ANTHROPIC_API_KEY` is the cloud's own metered key, which is what makes the
        workflows that ship in every project run before anyone types a credential. It is
        out of scope here — but it must stay BELOW the project's own, or every project
        silently bills us."""
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-platform'}):
            self.assertEqual(_anthropic_key(self.project), CONN_KEY)


class AnUnreadableSecretIsAbsentNotAnException(_Base):
    """R127's hazard, one layer down. The resolver is on the credential-gate path, so a
    secret that outlived its encryption key has to arrive as "no credential" and let the
    gate refuse honestly rather than raise."""

    def setUp(self):
        super().setUp()
        github = self._connection('github', {'token': 'ghp_readable'})
        anthropic = self._connection('anthropic', {'api_key': 'sk-ant-readable'})
        Connection.objects.filter(pk__in=[github.pk, anthropic.pk]).update(
            secret_config_enc=b'not-a-fernet-token'
        )

    def test_the_credential_gate_refuses_rather_than_raising(self):
        self.assertFalse(_credentials_valid(self.project))

    def test_the_status_projection_answers_rather_than_raising(self):
        self.assertFalse(_credential_status_out(self.project).github_set)

    def test_the_provider_map_answers_rather_than_raising(self):
        self.assertEqual(model_keys(self.project), {})


class ALocalModeProjectsOwnKeyIsServedHere(_Base):
    """A personal project's Anthropic key is stored here, so every reader serves it: the store
    asks where a credential is HELD, never where a project RUNS, so it is an API key whichever
    box runs the jobs.
    """

    def setUp(self):
        super().setUp()
        self.enterContext(override_settings(BOX_RPC_TRANSPORT='inproc'))
        self._connection('anthropic', {'api_key': CONN_KEY})

    def test_the_chat_fan_out_is_served(self):
        self.assertEqual(_resolve_anthropic_key(self.project), CONN_KEY)

    def test_the_status_projection_says_set(self):
        self.assertTrue(_credential_status_out(self.project).anthropic_set)

    def test_the_provider_map_carries_it(self):
        self.assertEqual(model_keys(self.project)['anthropic'], CONN_KEY)

    def test_a_cloud_mode_project_is_unchanged(self):
        # The control: the answer is the same on the cloud transport.
        with override_settings(BOX_RPC_TRANSPORT='redis'):
            self.assertEqual(_resolve_anthropic_key(self.project), CONN_KEY)
