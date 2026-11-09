"""Revoking a credential, on cloud.

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_cred_clear

Until `clear` landed, NO endpoint could remove a credential at all. Every writer is guarded on
non-blank (`credentials.py`, `projects.py`, `web_credentials.py`) so a blank means "leave this
alone" — right, and load-bearing: the UI cannot echo a secret back, so a blank field is the
normal state of a form the user is not editing. `clear` is the explicit opt-in beside that
guard, not a relaxation of it.

**This file used to be mostly about the two halves of a clear.** Cloud had TWO records — the
legacy `ProjectCredential` column and the connection row adoption made from it — and nulling
one while leaving the other looked like a successful revocation from every surface and was
not one. Step 6b deleted the column, so there is one record and one deletion, and the class
of bug is gone rather than guarded.

What survives is the assertion that always mattered: `TheTokenActuallyStopsActing` asks the
RESOLVER, never the tables. *"I removed my credential and it kept working"* is the sentence
R292 exists to make impossible, and only the resolver can say whether it is true.
"""

from ninja.errors import HttpError

from credentials_core import ANTHROPIC, GITHUB

from ..credresolve import resolved_anthropic, resolved_github
from ..factories import project_connections
from .test_credwrite import ANTH_KEY, GH_OTHER, GH_TOKEN, _Base


class _ClearBase(_Base):
    def _stock(self):
        """A project holding its own Anthropic key, in a workspace holding GitHub (R617)."""
        self._conn(secrets={'token': GH_TOKEN})
        self.assertEqual(self._put(anthropic_key=ANTH_KEY).status_code, 200)


class TheTokenActuallyStopsActing(_ClearBase):
    """The assertion that matters. Not "the row is gone" — that is the bookkeeping; this is
    the harm."""

    def test_a_project_never_clears_the_workspaces_github(self):
        # GitHub is the workspace's (R617): removing it is the Integrations tab's act.
        self._stock()
        self.assertEqual(self._put(clear=[GITHUB]).status_code, 422)
        self.assertEqual(resolved_github(self._fresh()).value, GH_TOKEN)

    def test_after_clearing_anthropic_nothing_resolves(self):
        self._stock()
        self.assertIsNotNone(resolved_anthropic(self._fresh()))
        self.assertEqual(self._put(clear=[ANTHROPIC]).status_code, 200)
        self.assertIsNone(resolved_anthropic(self._fresh()))

    def test_the_status_the_user_reads_agrees(self):
        self._stock()
        body = self._put(clear=[ANTHROPIC]).json()
        self.assertFalse(body['anthropic_set'])

    def test_the_record_itself_is_gone_not_merely_emptied(self):
        """A row kept for tidiness once its secret is gone is an identity the Integrations
        surface lists and the resolver offers, holding nothing — "connected, but not really",
        which is the state that screen exists to stop reporting."""
        self._stock()
        self._put(clear=[ANTHROPIC])
        self.assertFalse(project_connections(self.project).filter(integration=ANTHROPIC).exists())

    def test_clearing_one_leaves_the_other_alone(self):
        self._stock()
        self._put(clear=[ANTHROPIC])
        self.assertIsNotNone(resolved_github(self._fresh()))
        self.assertIsNone(resolved_anthropic(self._fresh()))


class EveryRecordGoes(_ClearBase):
    """`clear` means "this project has no GitHub credential", not "the preferred one is gone".

    The old rule was the opposite — only rows ADOPTION created were removed, because a
    hand-made connection was a secret the user had entered on a different screen and the
    column they had just cleared was not it. There is no other screen and no column now:
    Integrations IS where the user entered it, and this endpoint is what its Remove button
    calls. Leaving a second row behind would serve a token the user was told was revoked.
    """

    def test_a_project_clear_of_github_removes_no_workspace_row(self):
        # GitHub is the workspace's (R617): the project route refuses, and the row stays.
        self._conn(secrets={'token': GH_OTHER})
        self.assertEqual(self._put(clear=[GITHUB]).status_code, 422)
        self.assertEqual(len(self._rows()), 1)

    def test_another_integration_is_untouched(self):
        slack = self._conn(integration='slack', name='team', secrets={'token': 'xoxb'})
        self._stock()
        self.assertEqual(self._put(clear=[ANTHROPIC]).status_code, 200)
        slack.refresh_from_db()
        self.assertEqual(slack.secret_config, {'token': 'xoxb'})
        self.assertIsNone(resolved_anthropic(self._fresh()))

    def test_another_projects_credential_is_untouched(self):
        # A clear takes THIS project's own AI account and nobody else's.
        from django.contrib.auth.models import User

        from ..factories import mkproject

        stranger = User.objects.create_user('stranger', 'stranger@test.com', 'pw')
        other = mkproject(owner=stranger, name='theirs', github_repo='acme/other')
        theirs = self._conn(
            integration=ANTHROPIC, project=other, name='theirs', secrets={'api_key': ANTH_KEY}
        )
        self._stock()
        self.assertEqual(self._put(clear=[ANTHROPIC]).status_code, 200)
        self.assertIsNone(resolved_anthropic(self._fresh()))
        theirs.refresh_from_db()
        self.assertEqual(theirs.secret_config['api_key'], ANTH_KEY)


class WhatAClearMayNotDo(_ClearBase):
    def test_a_blank_field_still_means_leave_alone(self):
        """The guard `clear` sits beside, and the reason it has to be explicit: a form the
        user is not editing sends blanks, because no surface can echo a secret back."""
        self._stock()
        self.assertEqual(self._put(github_token='', anthropic_key='').status_code, 200)
        self.assertEqual(resolved_github(self._fresh()).value, GH_TOKEN)
        self.assertEqual(resolved_anthropic(self._fresh()).value, ANTH_KEY)

    def test_an_unknown_name_is_refused(self):
        self._stock()
        self.assertEqual(self._put(clear=['slack']).status_code, 422)
        self.assertEqual(resolved_github(self._fresh()).value, GH_TOKEN)

    def test_clearing_and_setting_in_one_request_ends_up_set(self):
        # "Drop this, here is the new one" is a rotation, not a revocation.
        self._stock()
        self._put(clear=[ANTHROPIC], anthropic_key='sk-ant-api03-rotated-key-0000000000')
        self.assertEqual(
            resolved_anthropic(self._fresh()).value, 'sk-ant-api03-rotated-key-0000000000'
        )

    def test_clearing_what_was_never_set_is_not_an_error(self):
        self.assertEqual(self._put(clear=[ANTHROPIC]).status_code, 200)
        self.assertIsNone(resolved_anthropic(self._fresh()))


class TheHttpErrorShapeIsDeclared(_ClearBase):
    """422 rather than a silent skip: a caller that sent a name we do not serve has a bug the
    user cannot see, and a clear that quietly does nothing is the failure mode being removed."""

    def test_the_refusal_names_what_it_refused(self):
        from devtools.api.credentials import _apply_clears

        with self.assertRaises(HttpError) as caught:
            _apply_clears(self.project, ['openai'])
        self.assertIn('openai', str(caught.exception))
