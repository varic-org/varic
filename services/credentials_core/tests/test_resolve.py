"""Precedence, refusal, and the absent capability — against a store made of dicts.

Run from services/:
    python -m unittest credentials_core.tests.test_resolve -v

The fake store IS the point of the Protocol: every rung below is exercised with no database,
no Fernet key and no keychain, which is why the same order can be trusted to hold on a plane
whose store is a Django queryset and on one whose store is sqlite plus a spawn env var.
"""

import unittest

from ..registry import (
    ANTHROPIC,
    ANTHROPIC_API_KEY,
    ANTHROPIC_SUBSCRIPTION,
    API_KEY,
    GITHUB,
    GITHUB_PAT,
    LOCAL,
    SUBSCRIPTION,
)
from ..resolve import resolve
from ..spec import ConnectionView

CLOUD = 'cloud'
PROJECT = 'p1'


class FakeStore:
    """An in-memory CredentialStore. Structural conformance only — nothing registers it.

    `secrets` is keyed by (view id, kind), so a store with no source for a kind simply has no
    entry and answers None: the absent capability, modelled the way a real store models it.
    """

    def __init__(self, views=(), secrets=None):
        self.views = list(views)
        self.secrets = dict(secrets or {})

    def connections(self, project_ref, integration):
        assert project_ref == PROJECT, 'the resolver must pass the ref through untouched'
        return [v for v in self.views if v.integration == integration]

    def secret(self, view, kind):
        return self.secrets.get((view.id, kind))


def _github_store(overrides=None):
    """A project's own connection, and a second one a step may name explicitly."""
    views = [
        ConnectionView(id='7', integration=GITHUB, name='acme GitHub'),
        ConnectionView(id='9', integration=GITHUB, name='deploy bot'),
    ]
    held = {
        ('7', GITHUB_PAT): 'own-token',
        ('9', GITHUB_PAT): 'named-token',
    }
    held.update(overrides or {})
    return FakeStore(views, held)


class PrecedenceLadder(unittest.TestCase):
    def test_an_explicitly_named_connection_wins_over_everything(self):
        got = resolve(_github_store(), PROJECT, GITHUB, CLOUD, connection_id='9')
        self.assertEqual(got.value, 'named-token')
        self.assertEqual(got.connection_id, '9')
        self.assertEqual(got.source_label, 'deploy bot')

    def test_an_int_connection_id_names_a_text_keyed_row(self):
        # One plane keys connections on int, the other on text. The resolver compares as
        # strings so a caller need not know which plane it is standing on.
        got = resolve(_github_store(), PROJECT, GITHUB, CLOUD, connection_id=9)
        self.assertEqual(got.value, 'named-token')

    def test_the_default_identity_takes_the_projects_own_connection(self):
        got = resolve(_github_store(), PROJECT, GITHUB, CLOUD)
        self.assertEqual(got.value, 'own-token')
        self.assertEqual(got.connection_id, '7')

    def test_the_first_own_connection_wins_when_there_are_several(self):
        # Order is the store's contract; the resolver must not re-sort or it would pick a
        # different credential than the store's own listing shows the user.
        store = FakeStore(
            [
                ConnectionView(id='2', integration=GITHUB, name='second'),
                ConnectionView(id='1', integration=GITHUB, name='first'),
            ],
            {('1', GITHUB_PAT): 'a', ('2', GITHUB_PAT): 'b'},
        )
        self.assertEqual(resolve(store, PROJECT, GITHUB, CLOUD).connection_id, '2')

    def test_a_connection_for_another_integration_is_not_a_candidate(self):
        store = FakeStore(
            [ConnectionView(id='1', integration=ANTHROPIC, name='key')],
            {('1', GITHUB_PAT): 'wrong', ('1', ANTHROPIC_API_KEY): 'sk-ant'},
        )
        self.assertIsNone(resolve(store, PROJECT, GITHUB, CLOUD))


class RefusalIsNeverAFallback(unittest.TestCase):
    """R92: there is never a fallback — if the user selects this and it cannot work, it
    fails. Every test here would pass just as loudly with a fallback in
    place, except that the wrong identity would already have posted under a public name."""

    def test_a_named_connection_that_does_not_exist_refuses(self):
        self.assertIsNone(resolve(_github_store(), PROJECT, GITHUB, CLOUD, connection_id='404'))

    def test_a_named_connection_with_no_secret_refuses(self):
        store = _github_store()
        del store.secrets[('9', GITHUB_PAT)]
        self.assertIsNone(resolve(store, PROJECT, GITHUB, CLOUD, connection_id='9'))

    def test_a_project_with_no_connection_refuses(self):
        self.assertIsNone(resolve(FakeStore(), PROJECT, GITHUB, CLOUD))

    def test_a_blank_secret_is_the_same_answer_as_no_secret(self):
        store = _github_store({('7', GITHUB_PAT): ''})
        self.assertIsNone(resolve(store, PROJECT, GITHUB, CLOUD))

    def test_an_integration_with_no_registry_row_refuses(self):
        store = FakeStore([ConnectionView(id='1', integration='slack', name='slack')])
        self.assertIsNone(resolve(store, PROJECT, 'slack', CLOUD))


class TheKindFollowsThePlane(unittest.TestCase):
    def _anthropic_store(self, secrets):
        return FakeStore([ConnectionView(id='3', integration=ANTHROPIC, name='Anthropic')], secrets)

    def test_cloud_resolves_the_api_key(self):
        store = self._anthropic_store({('3', ANTHROPIC_API_KEY): 'sk-ant-api'})
        got = resolve(store, PROJECT, ANTHROPIC, CLOUD)
        self.assertEqual((got.kind, got.value), (ANTHROPIC_API_KEY, 'sk-ant-api'))

    def test_local_resolves_the_subscription(self):
        store = self._anthropic_store({('3', ANTHROPIC_SUBSCRIPTION): 'sk-ant-oat01'})
        got = resolve(store, PROJECT, ANTHROPIC, LOCAL)
        self.assertEqual((got.kind, got.value), (ANTHROPIC_SUBSCRIPTION, 'sk-ant-oat01'))

    def test_a_store_with_no_source_for_the_kind_refuses_rather_than_raising(self):
        # The real shape of this: the cloud store holds no subscription token at all — it
        # lives in the desktop OS keychain. An absent capability, not an error.
        store = self._anthropic_store({('3', ANTHROPIC_API_KEY): 'sk-ant-api'})
        self.assertIsNone(resolve(store, PROJECT, ANTHROPIC, LOCAL))

    def test_the_registry_label_stands_in_for_an_unnamed_connection(self):
        store = FakeStore(
            [ConnectionView(id='3', integration=ANTHROPIC)],
            {('3', ANTHROPIC_API_KEY): 'sk-ant-api'},
        )
        self.assertEqual(
            resolve(store, PROJECT, ANTHROPIC, CLOUD).source_label, 'Anthropic API key'
        )


class AStoredChoiceBeatsThePlane(unittest.TestCase):
    """The Django backend keeps `Project.model_access` and passes it; the orchestrator passes
    nothing and must resolve exactly as it did before the argument existed."""

    BOTH = {('3', ANTHROPIC_API_KEY): 'sk-ant-api', ('3', ANTHROPIC_SUBSCRIPTION): 'sk-ant-oat01'}

    def _store(self):
        return FakeStore(
            [ConnectionView(id='3', integration=ANTHROPIC, name='Anthropic')], self.BOTH
        )

    def test_a_cloud_project_that_chose_its_subscription_resolves_the_token(self):
        got = resolve(self._store(), PROJECT, ANTHROPIC, CLOUD, model_access=SUBSCRIPTION)
        self.assertEqual((got.kind, got.value), (ANTHROPIC_SUBSCRIPTION, 'sk-ant-oat01'))

    def test_a_local_project_that_chose_an_api_key_resolves_the_key(self):
        got = resolve(self._store(), PROJECT, ANTHROPIC, LOCAL, model_access=API_KEY)
        self.assertEqual((got.kind, got.value), (ANTHROPIC_API_KEY, 'sk-ant-api'))

    def test_saying_nothing_is_the_plane_as_before(self):
        self.assertEqual(resolve(self._store(), PROJECT, ANTHROPIC, LOCAL).value, 'sk-ant-oat01')
        self.assertEqual(resolve(self._store(), PROJECT, ANTHROPIC, CLOUD).value, 'sk-ant-api')

    def test_a_choice_nobody_has_heard_of_refuses(self):
        self.assertIsNone(resolve(self._store(), PROJECT, ANTHROPIC, CLOUD, model_access='barter'))

    def test_the_choice_selects_nothing_for_github(self):
        got = resolve(_github_store(), PROJECT, GITHUB, CLOUD, model_access=SUBSCRIPTION)
        self.assertEqual((got.kind, got.value), (GITHUB_PAT, 'own-token'))


class TheStoreIsTheOnlyIO(unittest.TestCase):
    def test_resolution_asks_the_store_for_exactly_one_secret(self):
        # A resolver that probed every view would decrypt (and on some hosts, network) for
        # identities the user did not choose.
        asked = []

        class Counting(FakeStore):
            def secret(self, view, kind):
                asked.append((view.id, kind))
                return super().secret(view, kind)

        store = Counting(_github_store().views, _github_store().secrets)
        resolve(store, PROJECT, GITHUB, CLOUD)
        self.assertEqual(asked, [('7', GITHUB_PAT)])


class ATurnedOffConnectionIsNeverSpentTest(unittest.TestCase):
    """`enabled` is a SECOND AXIS, and this is where the promise is kept.

    Not at the button. If the only thing stopping a run from spending a turned-off connection
    were that the UI does not offer it, turn-off would be a lie — every non-UI caller (the
    webhook path, the runner credential endpoint, a step naming a connection id) would go on
    spending it, and nothing would fail visibly.
    """

    def test_a_disabled_row_is_not_spent(self):
        store = _github_store()
        store.views[0] = ConnectionView(
            id='7', integration=GITHUB, name='acme GitHub', enabled=False
        )
        got = resolve(store, PROJECT, GITHUB, CLOUD)
        self.assertEqual(
            got.value,
            'named-token',
            'a turned-off connection still acted — the resolver read it as an ordinary row',
        )

    def test_a_project_whose_only_row_is_disabled_REFUSES(self):
        store = FakeStore(
            [ConnectionView(id='7', integration=GITHUB, name='acme GitHub', enabled=False)],
            {('7', GITHUB_PAT): 'own-token'},
        )
        self.assertIsNone(
            resolve(store, PROJECT, GITHUB, CLOUD),
            'turning the last connection off produced a credential instead of a refusal',
        )

    def test_an_EXPLICITLY_NAMED_disabled_connection_refuses_rather_than_falling_through(self):
        """Rung 1 is filtered too, and the refusal is the point.

        A step that names a row the user has switched off must fail loudly. Falling through to
        whichever other credential the project happens to hold is the silent identity swap
        `resolve`'s own docstring forbids — the graph asked for THIS identity.
        """
        store = _github_store()
        store.views[1] = ConnectionView(
            id='9', integration=GITHUB, name='deploy bot', enabled=False
        )
        self.assertIsNone(
            resolve(store, PROJECT, GITHUB, CLOUD, connection_id='9'),
            'a named disabled connection resolved — either it was spent, or a different '
            'credential silently stood in for the one the step asked for',
        )

    def test_every_row_disabled_refuses(self):
        store = _github_store()
        store.views[0] = ConnectionView(
            id='7', integration=GITHUB, name='acme GitHub', enabled=False
        )
        store.views[1] = ConnectionView(
            id='9', integration=GITHUB, name='deploy bot', enabled=False
        )
        self.assertIsNone(resolve(store, PROJECT, GITHUB, CLOUD))

    def test_a_view_that_says_nothing_is_spendable(self):
        """The default is True, matching the column default on both planes — a store that
        predates the flag behaves exactly as it did, rather than refusing everything."""
        store = FakeStore(
            [ConnectionView(id='7', integration=GITHUB, name='acme GitHub')],
            {('7', GITHUB_PAT): 'own-token'},
        )
        self.assertEqual(resolve(store, PROJECT, GITHUB, CLOUD).value, 'own-token')


if __name__ == '__main__':
    unittest.main()
