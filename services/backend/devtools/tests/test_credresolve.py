"""The cloud credential provider: connection rows, and the one identity with no row.

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_credresolve

There used to be THREE sources, and this file existed mostly for the distinction between the
two of them with no id: a `Connection` row is the project's own and has an id, the legacy
`ProjectCredential` secret was ALSO the project's own and had none, and the varic-bot token
is ambient and has none either. `ConnectionView.shared` is what kept the last two apart, and
collapsing them puts a review under a name the user did not choose (R92).

The legacy secret is gone (Step 6b), so `id is None` and `shared` now coincide — and the flag
stays anyway, gated by `TheBotIsNotAFallback` below. It is not redundant: `id is None` is a
fact about storage and `shared` is a fact about WHOSE identity it is, and every future
row-less identity (a GitHub App installation token, Phase 3) is the project's own again.
"""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from agentbuilder.models import Connection
from credentials_core import (
    ADOPTED_FROM,
    ANTHROPIC,
    ANTHROPIC_API_KEY,
    ANTHROPIC_SUBSCRIPTION,
    BOT,
    CONFLICT_WINNER_ID,
    FROM_PROJECT_CREDENTIAL,
    GITHUB,
    OWN_ONLY,
    POST_REVIEW,
    resolve,
)

from ..credresolve import BOT_LABEL, DjangoCredentialStore, github_token_for, resolved_github
from ..factories import mkproject

CLOUD = 'cloud'
BOT_TOKEN = 'ghp_varic_bot'


class _Base(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('cred', 'cred@test.com', 'pw')
        self.project = mkproject(owner=self.user, name='resolve-me')
        self.store = DjangoCredentialStore(self.project)

    def _connection(self, integration=GITHUB, name='own', secrets=None, project=None):
        row = Connection(
            owner=self.user,
            project=project or self.project,
            integration=integration,
            name=name,
        )
        row.secret_config = secrets or {}
        row.save()
        return row


class TheTwoSources(_Base):
    def test_a_connection_rows_token_comes_out_of_its_secret_config(self):
        row = self._connection(secrets={'token': 'ghp_row'})
        got = resolve(self.store, self.project, GITHUB, CLOUD)
        self.assertEqual((got.value, got.connection_id), ('ghp_row', str(row.pk)))

    def test_a_project_with_no_row_resolves_nothing(self):
        # A REFUSAL, not a fallback. There is no second store to try — the whole point of
        # the consolidation — so "no connection" is "no credential", said once.
        self.assertIsNone(resolve(self.store, self.project, GITHUB, CLOUD))
        self.assertEqual(self.store.connections(self.project, GITHUB), [])

    @override_settings(VARIC_GITHUB_BOT_TOKEN=BOT_TOKEN)
    def test_the_bot_acts_only_when_the_project_chose_it(self):
        self._connection(secrets={'token': 'ghp_row'})
        as_bot = resolve(
            self.store, self.project, GITHUB, CLOUD, review_identity=BOT, purpose=POST_REVIEW
        )
        self.assertEqual((as_bot.value, as_bot.source_label), (BOT_TOKEN, BOT_LABEL))
        self.assertEqual(resolve(self.store, self.project, GITHUB, CLOUD).value, 'ghp_row')

    def test_no_bot_token_configured_means_no_shared_identity_at_all(self):
        # VARIC_GITHUB_BOT_TOKEN is not provisioned on any server today.
        self._connection(secrets={'token': 'ghp_row'})
        views = self.store.connections(self.project, GITHUB)
        self.assertEqual([v.shared for v in views], [False])

    def test_rows_come_back_in_creation_order_not_alphabetical_order(self):
        # This used to assert `Connection.Meta.ordering` (['integration', 'name']) — i.e. the
        # resolver preferred connections ALPHABETICALLY. The resolver takes the FIRST own
        # connection, so that made which credential acts a function of what somebody called a
        # row, and a rename a silent credential change. Creation order is stable, meaningful
        # (the oldest row is the one that has been acting) and immune to a rename.
        for name in ('zeta', 'alpha', 'mid'):
            self._connection(name=name, secrets={'token': f'ghp_{name}'})
        views = self.store.connections(self.project, GITHUB)
        self.assertEqual([v.name for v in views], ['zeta', 'alpha', 'mid'])


class TheBotIsNotAFallback(_Base):
    """R92, in both directions, and the reason `shared` is a flag rather than `id is None`.

    A project gets varic-bot by CHOOSING it and never by running out of its own credentials;
    a project that chose it and cannot have it is REFUSED rather than quietly signed with the
    human's own token. Both failures are discovered by reading a public PR, which is why they
    are gated rather than merely coded.
    """

    @override_settings(VARIC_GITHUB_BOT_TOKEN=BOT_TOKEN)
    def test_the_default_identity_takes_the_projects_own_row_not_the_bot(self):
        self._connection(secrets={'token': 'ghp_row'})
        got = resolve(self.store, self.project, GITHUB, CLOUD)
        self.assertEqual(got.value, 'ghp_row')

    @override_settings(VARIC_GITHUB_BOT_TOKEN=BOT_TOKEN)
    def test_a_project_with_no_row_still_does_not_get_the_bot(self):
        self.assertIsNone(resolve(self.store, self.project, GITHUB, CLOUD))

    @override_settings(VARIC_GITHUB_BOT_TOKEN=BOT_TOKEN)
    def test_choosing_the_bot_takes_the_bot_not_the_projects_own_row(self):
        self._connection(secrets={'token': 'ghp_row'})
        got = resolve(
            self.store, self.project, GITHUB, CLOUD, review_identity=BOT, purpose=POST_REVIEW
        )
        self.assertEqual((got.value, got.source_label), (BOT_TOKEN, BOT_LABEL))

    def test_choosing_the_bot_with_none_configured_refuses_the_projects_own_token(self):
        # No fallback, in the direction that matters: the user asked to post as varic-bot,
        # and their own token answering instead is a public identity swap.
        self._connection(secrets={'token': 'ghp_row'})
        self.assertIsNone(
            resolve(
                self.store, self.project, GITHUB, CLOUD, review_identity=BOT, purpose=POST_REVIEW
            )
        )

    def test_the_shared_identity_cannot_be_named_by_id(self):
        self._connection(secrets={'token': 'ghp_row'})
        with override_settings(VARIC_GITHUB_BOT_TOKEN=BOT_TOKEN):
            for named in ('None', '', '0'):
                self.assertIsNone(
                    resolve(self.store, self.project, GITHUB, CLOUD, connection_id=named), named
                )


class AnthropicOnCloud(_Base):
    def test_a_rows_api_key_comes_out_of_its_secret_config(self):
        self._connection(integration=ANTHROPIC, name='Claude', secrets={'api_key': 'sk-ant-row'})
        got = resolve(self.store, self.project, ANTHROPIC, CLOUD)
        self.assertEqual((got.value, got.kind), ('sk-ant-row', ANTHROPIC_API_KEY))

    def test_there_is_no_shared_anthropic_identity(self):
        # The bot is GitHub-only: there is no shared Anthropic account to fall back to, and
        # inventing one would bill somebody else's key.
        with override_settings(VARIC_GITHUB_BOT_TOKEN=BOT_TOKEN):
            self.assertIsNone(resolve(self.store, self.project, ANTHROPIC, CLOUD))

    def test_the_github_review_identity_does_not_reach_across_to_anthropic(self):
        # R302's second defect, at the store. Asking for Anthropic as the bot used to
        # short-circuit before any row was read and answer None — so a project that chose
        # varic-bot for its GitHub reviews had no model credential at all.
        self._connection(integration=ANTHROPIC, name='Claude', secrets={'api_key': 'sk-ant-row'})
        with override_settings(VARIC_GITHUB_BOT_TOKEN=BOT_TOKEN):
            for purpose in (OWN_ONLY, POST_REVIEW):
                got = resolve(
                    self.store,
                    self.project,
                    ANTHROPIC,
                    CLOUD,
                    review_identity=BOT,
                    purpose=purpose,
                )
                self.assertEqual(got.value, 'sk-ant-row')

    @override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=False)
    def test_there_is_no_subscription_token_on_this_plane(self):
        # The hosted setting. An absent capability, not a stub that raises: no server holds
        # a Claude subscription token until the owner turns the store on. Even with a token
        # stuffed into the row under the key the registry names, hosted must not serve it —
        # to the store's caller, or to a resolution that asks for that kind by name.
        self._connection(
            integration=ANTHROPIC, name='Claude', secrets={'oauth_token': 'sk-ant-oat01'}
        )
        view = self.store.connections(self.project, ANTHROPIC)[0]
        self.assertIsNone(self.store.secret(view, ANTHROPIC_SUBSCRIPTION))
        self.assertIsNone(
            resolve(self.store, self.project, ANTHROPIC, CLOUD, model_access='subscription')
        )

    @override_settings(MODEL_ACCESS_SUBSCRIPTION_STORE=True)
    def test_a_subscription_token_is_served_only_to_a_caller_that_asks_for_that_kind(self):
        # Where the store is on (the desktop profile) it holds one — and the plane's own
        # resolution, which every API-key reader uses, still never yields it: a subscription
        # token is not billable API access.
        self._connection(
            integration=ANTHROPIC, name='Claude', secrets={'oauth_token': 'sk-ant-oat01'}
        )
        view = self.store.connections(self.project, ANTHROPIC)[0]
        self.assertEqual(self.store.secret(view, ANTHROPIC_SUBSCRIPTION), 'sk-ant-oat01')
        self.assertIsNone(resolve(self.store, self.project, ANTHROPIC, CLOUD))
        got = resolve(self.store, self.project, ANTHROPIC, CLOUD, model_access='subscription')
        self.assertEqual((got.value, got.kind), ('sk-ant-oat01', ANTHROPIC_SUBSCRIPTION))

    def test_a_github_row_is_not_an_anthropic_candidate(self):
        self._connection(secrets={'token': 'ghp_row'})
        self.assertEqual(self.store.connections(self.project, ANTHROPIC), [])


class Tenancy(_Base):
    def test_another_projects_connection_is_not_a_candidate(self):
        other = mkproject(owner=self.user, name='other')
        self._connection(secrets={'token': 'ghp_other'}, project=other)
        self.assertIsNone(resolve(self.store, self.project, GITHUB, CLOUD))

    def test_naming_another_projects_connection_by_id_reads_nothing(self):
        # `connection_id` arrives from a workflow step's stored config. The re-fetch in
        # `secret()` is scoped to the project for exactly this: an id from another tenant
        # must read nothing, not that tenant's token.
        other = mkproject(owner=self.user, name='other')
        row = self._connection(secrets={'token': 'ghp_other'}, project=other)
        self.assertIsNone(
            resolve(self.store, self.project, GITHUB, CLOUD, connection_id=str(row.pk))
        )


class TheLoserMustNotWin(_Base):
    """Which identity acts may not be decided by what a user called a row.

    `Connection.Meta.ordering` is `['integration', 'name']`, so before this the resolver
    preferred connections ALPHABETICALLY. The Integrations layer was built for `prod-db` vs
    `analytics-db`, so people name rows freely — and every realistic name sorting after
    `GitHub (from Settings)` (`My GitHub`, `Personal`, `Work`, `Zed`) would have lost to a row
    the backfill had just created. That is "the loser wins", the bug this phase deletes,
    reintroduced by the migration meant to fix it.
    """

    def test_a_connection_named_zed_still_beats_an_adopted_row(self):
        # `adopted_from` outranks nothing by age: `preference_key` puts rows the USER made
        # ahead of rows a backfill made, whatever their pks. No backfill can create this
        # shape any more — adoption is deleted — but the provenance key is persisted, so a
        # machine migrated before Step 6b still carries it and must still lose to intent.
        theirs = self._connection(name='Zed', secrets={'token': 'ghp_zed'})
        artifact = self._connection(name='GitHub (from Settings)', secrets={'token': 'ghp_old'})
        artifact.public_config = {ADOPTED_FROM: FROM_PROJECT_CREDENTIAL}
        artifact.save()
        resolved = resolve(self.store, self.project, GITHUB, CLOUD)
        self.assertEqual(resolved.value, 'ghp_zed')
        self.assertEqual(resolved.connection_id, str(theirs.pk))

    def test_a_connection_the_user_made_later_beats_an_adopted_row(self):
        # Age is evidence of what has been acting — between two rows that both predate us.
        # Between an artifact and an intent, intent wins, even though the artifact is older.
        artifact = self._connection(name='GitHub (from Settings)', secrets={'token': 'ghp_old'})
        artifact.public_config = {ADOPTED_FROM: FROM_PROJECT_CREDENTIAL}
        artifact.save()
        theirs = self._connection(name='Zed', secrets={'token': 'ghp_typed_just_now'})
        resolved = resolve(self.store, self.project, GITHUB, CLOUD)
        self.assertEqual(resolved.value, 'ghp_typed_just_now')
        self.assertEqual(resolved.connection_id, str(theirs.pk))

    def test_creation_order_decides_when_nothing_recorded_a_winner(self):
        oldest = self._connection(name='Zed', secrets={'token': 'ghp_oldest'})
        self._connection(name='Aardvark', secrets={'token': 'ghp_newest'})
        resolved = resolve(self.store, self.project, GITHUB, CLOUD)
        self.assertEqual(resolved.value, 'ghp_oldest')
        self.assertEqual(resolved.connection_id, str(oldest.pk))

    def test_a_recorded_winner_beats_creation_order_too(self):
        # The hoist tested on its own terms. Adoption cannot currently BUILD this shape — it
        # always records a winner that is older than the row naming it, so with `pk` ordering
        # the hoist never changes the answer today. It is here because `conflict_winner_id` is
        # a promise ("the pre-existing connection wins", R293) and a promise the resolver only
        # keeps by accident is one the next ordering change silently breaks. The fixture is
        # therefore built by hand, and that is stated rather than disguised.
        #
        # KEPT ON PURPOSE, and here is when to delete it. R293 specifies a "use the other
        # instead" action that is NOT built. If Step 5 lands it as DELETE-THE-LOSER, this hoist
        # stays unreachable forever and should be removed. If it instead records the new winner
        # and leaves both rows — at least as likely, and the more consistent reading of a shard
        # that forbids deleting a user's secret everywhere else — then a higher-pk row becomes
        # the winner and this is the only thing keeping the promise. It exists BEFORE the UI
        # that depends on it because the failure if it does not is silent and identity-shaped.
        adopted = self._connection(name='GitHub (from Settings)', secrets={'token': 'ghp_loser'})
        winner = self._connection(name='Zed', secrets={'token': 'ghp_winner'})
        adopted.public_config = {CONFLICT_WINNER_ID: winner.pk}
        adopted.save()
        resolved = resolve(self.store, self.project, GITHUB, CLOUD)
        self.assertEqual(resolved.value, 'ghp_winner')
        self.assertEqual(resolved.connection_id, str(winner.pk))

    def test_anthropic_is_ordered_the_same_way(self):
        # One precedence, both vendors. Per-vendor ordering is not explainable to anyone.
        theirs = self._connection(
            integration=ANTHROPIC, name='Zed', secrets={'api_key': 'sk-ant-zed'}
        )
        artifact = self._connection(
            integration=ANTHROPIC,
            name='Anthropic (from Settings)',
            secrets={'api_key': 'sk-ant-old'},
        )
        artifact.public_config = {ADOPTED_FROM: FROM_PROJECT_CREDENTIAL}
        artifact.save()
        resolved = resolve(self.store, self.project, ANTHROPIC, CLOUD)
        self.assertEqual(resolved.value, 'sk-ant-zed')
        self.assertEqual(resolved.connection_id, str(theirs.pk))


class GitHubIsTheWorkspaces(_Base):
    """Integrations are workspace-only: a project's own GitHub row is never a rung, so the
    workspace's acts -- and a project that chose varic-bot still gets the bot."""

    def setUp(self):
        super().setUp()
        self._connection(secrets={'token': 'ghp_project_row'})
        ws_row = Connection(owner=self.user, workspace=self.project.workspace, integration=GITHUB)
        ws_row.secret_config = {'token': 'ghp_workspace_row'}
        ws_row.save()

    def test_the_workspaces_row_acts_not_the_projects(self):
        self.assertEqual(github_token_for(self.project), 'ghp_workspace_row')

    @override_settings(VARIC_GITHUB_BOT_TOKEN=BOT_TOKEN)
    def test_a_project_that_chose_the_bot_still_gets_it(self):
        self.project.review_identity = BOT
        got = resolved_github(self.project, purpose=POST_REVIEW)
        self.assertEqual((got.value, got.source_label), (BOT_TOKEN, BOT_LABEL))


class TheLabelsMatchWhatUsersAlreadySee(_Base):
    """`credresolve` keeps its own copy rather than importing `agentbuilder` at module level,
    which would close the app-loading loop. A copy that drifts renames an identity the user
    recognises, so it is pinned instead of trusted."""

    def test_the_bot_label_is_the_webhook_paths_label(self):
        from agentbuilder import github_identity

        self.assertEqual(BOT_LABEL, github_identity.IDENTITY_BOT)


class TheModuleLevelImportGraphStaysAcyclic(TestCase):
    def test_credresolve_does_not_import_agentbuilder_at_module_level(self):
        # `agentbuilder` imports `devtools` (models, crypto, api) freely, so the reverse at
        # module level breaks app loading — a failure that shows up as an unrelated import
        # error at boot, not here. Function-local is the tree's established shape
        # (`devtools/tasks/runs.py`); this is what keeps it that way.
        import ast
        import pathlib

        pkg = pathlib.Path(__file__).resolve().parent.parent / 'credresolve'
        offenders = []
        for path in sorted(pkg.glob('*.py')):
            for node in ast.iter_child_nodes(ast.parse(path.read_text(encoding='utf-8'))):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                    names = [node.module]
                if any(n.split('.')[0] == 'agentbuilder' for n in names):
                    offenders.append(f'{path.name}:{node.lineno}')
        self.assertEqual(offenders, [])
