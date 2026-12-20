"""Step 4 of the credential consolidation: every reader asks the same resolver (R291).

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_credreaders

`test_credresolve` proves the RESOLVER. This file proves the CALL SITES — a different
claim, and the one the reported bug actually lives in. Before this step a project with a
good token in Integrations and a stale one in Settings had working workflows and broken
coding runs, because `rb_github` preferred the connection, `github_identity` never looked
at one, `runner_host` could not see one at all, and `run_builder` preferred the column for
Anthropic. Four chains, three winners, two secrets ranked against each other.

So the assertions here are deliberately about AGREEMENT and about the project the old
readers could not serve: a CONNECTION-ONLY project, with no `ProjectCredential` row at all.
It could not run a cloud coding job (the runner endpoint 404'd on the missing row), could not
clone, could not list branches, and looked Anthropic-less to the model picker while a workflow
LLM node billed happily to that same key.

**That project is now every project** (Step 6b): the columns the other readers used to prefer
are dropped and both writers put the secret on the connection, so a suite that could once
distinguish "which of the two did this reader pick" now has one record to pick from. What is
left to prove — and what still fails if a reader grows a private path — is that each reader
gets the ONE answer, and that a project with nothing resolvable is refused rather than served
a null.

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
from ..models import ProjectCredential, RunnerToken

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

    def _credential_row(self, **fields):
        """A `ProjectCredential` — which after Step 6b holds NO identity at all, only the
        app-env and the non-Anthropic vendor keys. Kept because the row surviving while
        holding nothing resolvable is exactly the trap `NothingResolvableIsStillA404` is
        about."""
        cred = ProjectCredential(project=self.project)
        for key, value in fields.items():
            setattr(cred, key, value)
        cred.save()
        # The reverse OneToOne caches; drop it or the readers see the absence we started with.
        self.project.refresh_from_db()
        return cred

    def _runner_credentials(self):
        token = RunnerToken.objects.create(project=self.project)
        return self.client.get(
            '/api/devtools/runner/credentials/', HTTP_AUTHORIZATION=f'Bearer {token.token}'
        )


class AConnectionOnlyProjectCanWork(_Base):
    """The project R291 exists for: its credentials live in Integrations and nowhere else,
    so it has no `ProjectCredential` row. Every one of these used to be a refusal."""

    def setUp(self):
        super().setUp()
        self._connection('github', {'token': CONN_TOKEN})
        self._connection('anthropic', {'api_key': CONN_KEY})

    def test_the_cloud_coding_runner_is_served_its_token(self):
        resp = self._runner_credentials()
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['github_token'], CONN_TOKEN)

    def test_the_runner_is_served_the_anthropic_key_in_both_shapes(self):
        body = self._runner_credentials().json()
        self.assertEqual(body['anthropic_key'], CONN_KEY)
        self.assertEqual(body['provider_keys']['anthropic'], CONN_KEY)

    def test_the_model_picker_can_see_anthropic(self):
        """The live bug: `credentialed_providers_for` read `provider_keys` off a row this
        project does not have, so the picker hid Claude and the claim gate refused — while
        a workflow LLM node ran on the very same key."""
        self.assertEqual(harness_resolve.connected_providers_for(self.project), ['anthropic'])

    def test_the_claim_gate_lets_it_run(self):
        self.assertTrue(_credentials_valid(self.project))

    def test_the_status_projection_says_connected_not_not_set(self):
        status = _credential_status_out(self.project)
        self.assertTrue(status.github_set)
        self.assertTrue(status.anthropic_set)

    def test_the_presence_gates_agree(self):
        """`repo_branches`, setup's GitHub refusal and the extension-build 403 all gate on
        presence, and all three used to gate on a column this project never wrote."""
        self.assertTrue(has_github(self.project))


class NothingResolvableIsStillA404(_Base):
    """The runner's 404 handling is tested on the runner side; it must keep firing.

    The trap this closes: the check used to be "is there a `ProjectCredential` row", and
    that row SURVIVES the consolidation — it still carries `app_env` and the non-Anthropic
    provider keys. A row-shaped check would therefore have turned "no credentials" into a
    200 full of nulls, which reaches the runner as a run that starts and cannot push."""

    def test_a_project_with_nothing_at_all(self):
        self.assertEqual(self._runner_credentials().status_code, 404)

    def test_a_row_holding_only_app_env_is_still_nothing(self):
        self._credential_row(app_env={'PORT': '3000'})
        self.assertEqual(self._runner_credentials().status_code, 404)

    def test_a_row_holding_a_non_anthropic_key_is_something(self):
        """The other side of the same line: an OpenAI-only project has no GitHub token and
        no Anthropic key, but it does have a credential, and 404 would be a lie."""
        cred = self._credential_row()
        cred.extra_provider_keys = {'openai': 'sk-oai'}
        cred.save()
        self.assertEqual(self._runner_credentials().status_code, 200)


class EveryGithubReaderNamesTheSameWinner(_Base):
    """Four readers, one answer. This is the reported bug as a test.

    It used to build the collision it was named for — a connection AND a Settings column,
    holding different tokens — because three of these four readers answered differently.
    There is one record now — a workspace holds one GitHub (R617) — so every reader must
    name that one row's token.
    """

    def setUp(self):
        super().setUp()
        self._connection('github', {'token': CONN_TOKEN})

    def test_the_webhook_and_stream_path_takes_the_connection(self):
        self.assertEqual(_github_token(self.project), CONN_TOKEN)

    def test_the_builder_path_takes_the_connection(self):
        self.assertEqual(_github_connector(self.project).client.token, CONN_TOKEN)

    def test_the_cloud_coding_runner_takes_the_connection(self):
        self.assertEqual(self._runner_credentials().json()['github_token'], CONN_TOKEN)

    def test_and_they_are_all_the_facade_s_answer(self):
        self.assertEqual(github_token_for(self.project), CONN_TOKEN)


class EveryAnthropicReaderNamesTheSameWinner(_Base):
    """Anthropic used to prefer the Settings column while GitHub preferred the connection —
    same screen, same two tables, opposite winners, and only the GitHub direction ever got a
    warning banner. Step 4 inverted Anthropic to match; Step 6b removed the loser. These
    four readers fan out to chat, chat-stream, preview, preview-twin, extract, streams,
    consul, the workflow LLM node and the runner's provider map, and they must not diverge.
    """

    def setUp(self):
        super().setUp()
        self._connection('anthropic', {'api_key': CONN_KEY})
        self._connection('anthropic', {'api_key': OLD_KEY}, name='second')

    def test_the_chat_and_preview_fan_out_takes_the_connection(self):
        self.assertEqual(_resolve_anthropic_key(self.project), CONN_KEY)

    def test_the_workflow_llm_node_takes_the_connection(self):
        self.assertEqual(_anthropic_key(self.project), CONN_KEY)

    def test_the_provider_map_the_runner_reads_takes_the_connection(self):
        self.assertEqual(model_keys(self.project)['anthropic'], CONN_KEY)

    def test_the_platform_metered_key_is_still_the_last_rung_and_only_that(self):
        """`ANTHROPIC_API_KEY` is the cloud's own metered key, which is what makes the
        workflows that ship in every project run before anyone types a credential. It is
        out of scope here — but it must stay BELOW the project's own, or every project
        silently bills us."""
        with patch.dict(os.environ, {'ANTHROPIC_API_KEY': 'sk-ant-platform'}):
            self.assertEqual(_anthropic_key(self.project), CONN_KEY)


class AnUnreadableSecretIsAbsentNotAnException(_Base):
    """R127's hazard, one layer down. The resolver is now on the CLAIM-GATE path, so a
    secret that outlived its encryption key has to arrive as "no credential" and let the
    gate refuse honestly — a raise here 500s every claim for that project instead."""

    def setUp(self):
        super().setUp()
        github = self._connection('github', {'token': 'ghp_readable'})
        anthropic = self._connection('anthropic', {'api_key': 'sk-ant-readable'})
        Connection.objects.filter(pk__in=[github.pk, anthropic.pk]).update(
            secret_config_enc=b'not-a-fernet-token'
        )

    def test_the_claim_gate_refuses_rather_than_raising(self):
        self.assertFalse(_credentials_valid(self.project))

    def test_the_status_projection_answers_rather_than_raising(self):
        self.assertFalse(_credential_status_out(self.project).github_set)

    def test_the_provider_map_answers_rather_than_raising(self):
        self.assertEqual(model_keys(self.project), {})


class ALocalModeProjectsOwnKeyIsServedHere(_Base):
    """The third defect: the READER was wrong, not the writer.

    A personal project's Anthropic key is stored here, so every reader serves it: the store
    asks where a credential is HELD, never where a project RUNS, so it is an API key whichever
    box runs the jobs.
    """

    def setUp(self):
        super().setUp()
        self.enterContext(override_settings(BOX_RPC_TRANSPORT='inproc'))
        self._connection('anthropic', {'api_key': CONN_KEY})

    def test_the_chat_and_preview_fan_out_is_served(self):
        self.assertEqual(_resolve_anthropic_key(self.project), CONN_KEY)

    def test_the_status_projection_says_set(self):
        self.assertTrue(_credential_status_out(self.project).anthropic_set)

    def test_the_provider_map_carries_it(self):
        self.assertEqual(model_keys(self.project)['anthropic'], CONN_KEY)

    def test_a_cloud_mode_project_is_unchanged(self):
        # The control: this always worked, and the fix must not have moved it.
        with override_settings(BOX_RPC_TRANSPORT='redis'):
            self.assertEqual(_resolve_anthropic_key(self.project), CONN_KEY)

    def test_a_subscription_row_not_on_this_computer_is_served_its_key(self):
        # A subscription spends only where the project runs here; elsewhere the runner is
        # told `api_key` and handed the key the project holds.
        self.project.model_access = 'subscription'
        self.project.save(update_fields=['model_access'])
        body = self._runner_credentials().json()
        self.assertEqual(body['auth_mode'], 'api_key')
        self.assertIsNone(body['oauth_token'])
        self.assertEqual(body['anthropic_key'], CONN_KEY)
