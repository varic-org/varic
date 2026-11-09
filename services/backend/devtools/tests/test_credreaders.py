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
from ninja.errors import HttpError

from agentbuilder.github_identity import _github_token_and_identity
from agentbuilder.models import Connection
from agentbuilder.rb_github import _posting_identity
from agentbuilder.run_builder import _anthropic_key, _github_connector

from ..api import _credential_status_out, _credentials_valid, _resolve_anthropic_key
from ..credresolve import POST_REVIEW, github_token_for, has_github, model_keys
from ..factories import connection_rung, mkproject, project_connections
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
        self.assertEqual(_github_token_and_identity(self.project)[0], CONN_TOKEN)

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


class R92HoldsOnEveryPath(_Base):
    """The ruling: there is never a fallback — if the user selects this and it cannot
    work, it fails. Both directions, because both fallbacks that
    used to exist posted under a name the user had not chosen — and a review carries a
    public name, so the wrong one is already published by the time anyone notices."""

    def setUp(self):
        super().setUp()
        self._connection('github', {'token': CONN_TOKEN})

    def _as_bot(self):
        self.project.review_identity = 'bot'
        self.project.save(update_fields=['review_identity'])

    def test_bot_with_no_bot_token_refuses_on_the_webhook_path(self):
        self._as_bot()
        with self.assertRaises(HttpError) as caught:
            _github_token_and_identity(self.project)
        self.assertEqual(caught.exception.status_code, 409)

    def test_bot_with_no_bot_token_refuses_on_the_review_path(self):
        """Was the LAST path still borrowing: it fell through to the project's own
        connection, so one project posted under two identities depending on which surface
        started the run.

        UNCHANGED CLAIM, NEWLY SCOPED CALL. `_github_connector` also pushes branches and runs
        action nodes, and those act as the project now, so the refusal is asserted where the
        review actually happens — with the purpose `rb_gate._approve_review_gate` passes."""
        self._as_bot()
        self.assertIsNone(_github_connector(self.project, posts_a_review=True))

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_the_shared_bot')
    def test_bot_that_is_provisioned_signs_the_review_and_only_the_review(self):
        """MOVED from `test_bot_that_is_provisioned_beats_the_projects_own_connection`,
        which pinned the disclosure defect: `github_token_for(project)` — the bare, purposeless
        call every consumer made — handed out the platform's shared PAT because the tenant had
        set one enum. It beats the project's own connection where a byline is at stake, and
        nowhere else."""
        self._as_bot()
        self.assertEqual(github_token_for(self.project, purpose=POST_REVIEW), 'ghp_the_shared_bot')
        self.assertEqual(github_token_for(self.project), CONN_TOKEN)

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_the_shared_bot')
    def test_the_gate_reads_the_credential_a_coding_run_will_spend(self):
        """MOVED from `test_the_gate_reads_the_bots_health_not_the_columns`.

        That test pinned the bot's health as the project's health, on the reasoning that the
        bot was what acted. It is not what acts any more except on a review: a coding run
        pushes branches as the project, so the claim gate and the eight health chips must
        report the credential that will do the pushing. Reporting the bot's health here would
        pass a project straight into a run it cannot finish — the same class of lie the
        original test was written to stop, now pointing the other way."""
        own = project_connections(self.project).get(integration='github', name='own')
        own.public_config = {'validated_at': None, 'validation_error': 'HTTP 401'}
        own.save()
        self._as_bot()
        status = _credential_status_out(self.project)
        # Set, because the project HAS a GitHub credential — and not valid, because the one it
        # has is the one that failed. The bot's blanket "vouched for by the operator" used to
        # cover this up.
        self.assertTrue(status.github_set)
        self.assertFalse(status.github_valid)
        self.assertIn('HTTP 401', status.last_validation_error)

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_the_shared_bot')
    def test_account_never_borrows_the_bot(self):
        self.assertEqual(github_token_for(self.project), CONN_TOKEN)

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_the_shared_bot')
    def test_account_with_nothing_of_its_own_refuses_rather_than_borrowing(self):
        project_connections(self.project).delete()
        with self.assertRaises(HttpError) as caught:
            _github_token_and_identity(self.project)
        self.assertEqual(caught.exception.status_code, 409)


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


class TheSharedBotIsAReviewBylineAndNothingElse(_Base):
    """R302, and the reason it exists.

    `review_identity` is an owner-settable enum beside a free-text repo name, and it used to
    be the ONLY gate on the platform's shared varic-bot PAT. A user in no workspace could
    create a local-mode project (which mints them a personal workspace), name any repository
    the bot can see, PATCH `review_identity` to 'bot', mint their own runner token and read
    the shared PAT out of `GET /runner/credentials/` — verified by execution against this
    branch's parent. The same rung was reachable from repo clones, branch listings, ticket
    file sets, rulebook scans, the cage and extension builds.

    So the test is not "the endpoint filters the bot out". It is that the RESOLVER's default
    is the project's own credential, which is what makes the consumer nobody has written yet
    safe as well.
    """

    def setUp(self):
        super().setUp()
        self._connection('github', {'token': CONN_TOKEN})
        self.project.review_identity = 'bot'
        self.project.save(update_fields=['review_identity'])

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_the_shared_bot')
    def test_the_runner_is_never_handed_the_shared_token(self):
        """THE DISCLOSURE ITSELF. This endpoint serializes what it resolves off the box to
        whoever holds a runner token, so it is the one call site where the difference between
        the two identities is a leak rather than a byline."""
        resp = self._runner_credentials()
        self.assertEqual(resp.json()['github_token'], CONN_TOKEN)
        # The whole payload, not just the field: the leak was one string arriving somewhere
        # a runner token can read, and asserting on the field alone would miss it moving.
        self.assertNotIn('ghp_the_shared_bot', resp.content.decode())

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_the_shared_bot')
    def test_a_bot_only_project_is_refused_a_run_and_told_why(self):
        """No own credential at all. The shared PAT must not stand in for one, and the
        refusal has to say something the owner can act on: their GitHub screen says connected,
        because reviews ARE connected."""
        project_connections(self.project).delete()
        resp = self._runner_credentials()
        self.assertEqual(resp.status_code, 404)
        detail = resp.json()['detail']
        self.assertIn('varic-bot', detail)
        self.assertIn("project's own GitHub credential", detail)
        self.assertNotIn('ghp_the_shared_bot', resp.content.decode())

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_the_shared_bot')
    def test_no_non_review_consumer_can_reach_the_shared_rung(self):
        """The seven other consumers all go through the facade with no purpose, so proving
        the facade's default answer proves each of them at once — and keeps proving it for
        the eighth. `has_github` is the presence half of the same question."""
        project_connections(self.project).delete()
        self.assertIsNone(github_token_for(self.project))
        self.assertFalse(has_github(self.project))

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_the_shared_bot')
    def test_a_review_posting_consumer_still_can(self):
        """The other direction, and it must not be lost: the whole point of the setting is
        that a review posts under the shared name."""
        token, label = _github_token_and_identity(self.project)
        self.assertEqual(token, 'ghp_the_shared_bot')
        self.assertEqual(_posting_identity(self.project, posts_a_review=True), label)
        # …and the byline for anything else names the project, because that is who acts.
        self.assertNotEqual(_posting_identity(self.project), label)

    @override_settings(VARIC_GITHUB_BOT_TOKEN='ghp_the_shared_bot')
    def test_the_anthropic_rung_ignores_the_github_review_identity(self):
        """The second, independent defect. `review_identity` was forwarded for EVERY
        integration and short-circuited before any row was read, and no plane offers a shared
        Anthropic view — so choosing the bot on the GitHub screen nulled the model credential
        on every step while the key sat in the store."""
        self._connection('anthropic', {'api_key': CONN_KEY})
        self.assertEqual(_resolve_anthropic_key(self.project), CONN_KEY)
        self.assertEqual(model_keys(self.project)['anthropic'], CONN_KEY)
        self.assertTrue(_credential_status_out(self.project).anthropic_set)


class ALocalModeProjectsOwnKeyIsServedHere(_Base):
    """The third defect: the READER was wrong, not the writer.

    A local-mode project can store an Anthropic key on this plane — the screen accepts it and
    the connection validates. Every cloud reader then refused to serve it, because the facade
    passed `project.execution_mode` as the plane and `kind_for` derived 'local ⟹ subscription'
    — a kind this store has no source for. The user was told to add a key in project settings,
    on the screen where they had just added one.

    `execution_mode` says where a project RUNS. The kind asks where its credential is HELD,
    and a key in these tables is held here, so it is an API key whichever box runs the jobs.
    """

    def setUp(self):
        super().setUp()
        self.project.execution_mode = 'local'
        self.project.save(update_fields=['execution_mode'])
        self._connection('anthropic', {'api_key': CONN_KEY})

    def test_the_chat_and_preview_fan_out_is_served(self):
        self.assertEqual(_resolve_anthropic_key(self.project), CONN_KEY)

    def test_the_status_projection_says_set(self):
        self.assertTrue(_credential_status_out(self.project).anthropic_set)

    def test_the_provider_map_carries_it(self):
        self.assertEqual(model_keys(self.project)['anthropic'], CONN_KEY)

    def test_a_cloud_mode_project_is_unchanged(self):
        # The control: this always worked, and the fix must not have moved it.
        self.project.execution_mode = 'cloud'
        self.project.save(update_fields=['execution_mode'])
        self.assertEqual(_resolve_anthropic_key(self.project), CONN_KEY)

    def test_auth_mode_is_the_stored_choice_and_the_key_is_still_served(self):
        # The subscription/api_key split that IS real on this plane stays where it was: the
        # runner payload's `auth_mode`, now read off `Project.model_access` — which is
        # 'subscription' for every local row the migration backfilled. Serving the key must
        # not have collapsed it.
        self.project.model_access = 'subscription'
        self.project.save(update_fields=['model_access'])
        body = self._runner_credentials().json()
        self.assertEqual(body['auth_mode'], 'subscription')
        self.assertIsNone(body['oauth_token'])
        self.assertEqual(body['anthropic_key'], CONN_KEY)
