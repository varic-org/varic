"""The cloud credential provider: which of a project's connections acts.

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_credresolve
"""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings

from agentbuilder.models import Connection
from credentials_core import (
    ADOPTED_FROM,
    ANTHROPIC,
    ANTHROPIC_API_KEY,
    ANTHROPIC_SUBSCRIPTION,
    CONFLICT_WINNER_ID,
    FROM_PROJECT_CREDENTIAL,
    GITHUB,
    resolve,
)

from ..credresolve import DjangoCredentialStore, github_token_for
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


class AnthropicOnCloud(_Base):
    def test_a_rows_api_key_comes_out_of_its_secret_config(self):
        self._connection(integration=ANTHROPIC, name='Claude', secrets={'api_key': 'sk-ant-row'})
        got = resolve(self.store, self.project, ANTHROPIC, CLOUD)
        self.assertEqual((got.value, got.kind), ('sk-ant-row', ANTHROPIC_API_KEY))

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
    workspace's acts."""

    def setUp(self):
        super().setUp()
        self._connection(secrets={'token': 'ghp_project_row'})
        ws_row = Connection(owner=self.user, workspace=self.project.workspace, integration=GITHUB)
        ws_row.secret_config = {'token': 'ghp_workspace_row'}
        ws_row.save()

    def test_the_workspaces_row_acts_not_the_projects(self):
        self.assertEqual(github_token_for(self.project), 'ghp_workspace_row')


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
