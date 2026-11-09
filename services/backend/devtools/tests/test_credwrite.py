"""Both cloud writers put the secret on the record that ACTS.

Run via preflight's backend gate:
    infra/scripts/backend_tests.sh devtools.tests.test_credwrite

This file replaces `test_credadopt.py` + `test_credadopt_writes.py`, and the replacement is
the point of Step 6b. Those two suites proved that a secret written into
`ProjectCredential.github_token_enc` was MIRRORED onto a connection, over a whole matrix of
already-existing data. There is no column to mirror from any more, so there is no matrix and
no adoption: `PUT /credentials/` and `POST /projects/` write the connection, once.

**The assertion that carries the file is not "a row exists".** It is that the row written is
the row `credresolve` would then RESOLVE. A writer that creates its own row while the
resolver prefers another reports a successful save and changes nothing the user can observe —
which is the *"I fixed it and it did not take"* this whole phase exists to delete. Every case
below ends at the resolver rather than at the table.

**The field names are load-bearing** (`TheWireNamesAreNotCosmetic`). django-ninja drops an
unknown field SILENTLY, so renaming `github_token` on either schema turns every shipped
client that sends one into a save that reports 200 and stores nothing.
"""

from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase

from agentbuilder.models import Connection
from credentials_core import ANTHROPIC, GITHUB, VALIDATED_AT

from ..credresolve import github_token_for, resolved_anthropic
from ..credresolve.store import scope_q
from ..credresolve.write import rung_for
from ..factories import _anthropic_ok, _gh_ok, mkproject
from ..models import ProjectCredential
from ..schemas import CredentialWriteIn, ProjectCreate

GH_TOKEN = 'ghp_typed_by_the_user'
GH_OTHER = 'ghp_already_in_integrations'
ANTH_KEY = 'sk-ant-typed-by-the-user'


class _Base(TestCase):
    """Shared by `test_cred_clear.py` through a sibling import rather than a third module:
    two files is not three (the rulebook's leaf threshold), and a harness nobody else needs
    is a file nobody else reads."""

    def setUp(self):
        self.user = User.objects.create_user('writer', 'writer@test.com', 'pw')
        self.project = mkproject(owner=self.user, name='write-me', github_repo='acme/app')
        self.client.force_login(self.user)

    def _conn(self, integration=GITHUB, name='own', secrets=None, public=None, project=None):
        project = project or self.project
        rung, _ = rung_for(project, integration, None)
        row = Connection(
            owner=self.user,
            project=rung,
            workspace=project.workspace,
            integration=integration,
            name=name,
            public_config=public or {},
        )
        row.secret_config = secrets or {}
        row.save()
        return row

    def _rows(self, integration=GITHUB, project=None):
        rung = scope_q(*rung_for(project or self.project, integration, None))
        return list(Connection.objects.filter(rung, integration=integration).order_by('id'))

    def _put(self, **body):
        with (
            patch('devtools.api._validate_github_token', return_value=_gh_ok()),
            patch('devtools.api._validate_anthropic_key', return_value=_anthropic_ok()),
        ):
            return self.client.put(
                f'/api/devtools/projects/{self.project.id}/credentials/',
                data=body,
                content_type='application/json',
            )

    def _create(self, **body):
        with (
            patch('devtools.api._validate_github_token', return_value=_gh_ok()),
            patch('devtools.api._validate_anthropic_key', return_value=_anthropic_ok()),
        ):
            return self.client.post(
                '/api/devtools/projects/',
                data={'name': 'fresh', 'github_repo': 'acme/fresh', **body},
                content_type='application/json',
            )

    def _fresh(self):
        """The project as the NEXT request would load it. Not `self.project`: the reverse
        one-to-one and the row cache both survive on the test's own instance, so a resolver
        asked through it can answer about state the endpoint has already changed."""
        from ..models import Project

        return Project.objects.get(pk=self.project.pk)


class TheWriteLandsOnTheRecordThatActs(_Base):
    def test_a_saved_anthropic_key_is_what_resolves(self):
        self.assertEqual(self._put(anthropic_key=ANTH_KEY).status_code, 200)
        self.assertEqual(resolved_anthropic(self._fresh()).value, ANTH_KEY)

    def test_the_anthropic_key_is_encrypted_at_rest(self):
        self._put(anthropic_key=ANTH_KEY)
        row = Connection.objects.get(pk=self._rows(ANTHROPIC)[0].pk)
        self.assertNotIn(ANTH_KEY.encode(), bytes(row.secret_config_enc))

    def test_a_second_save_updates_the_same_row(self):
        self._put(anthropic_key=ANTH_KEY)
        self._put(anthropic_key='sk-ant-rotated')
        self.assertEqual(len(self._rows(ANTHROPIC)), 1, 'a row per rotation')
        self.assertEqual(resolved_anthropic(self._fresh()).value, 'sk-ant-rotated')

    def test_the_row_is_owned_by_the_project_owner(self):
        self._put(anthropic_key=ANTH_KEY)
        self.assertEqual(self._rows(ANTHROPIC)[0].owner_id, self.user.id)


class AProjectNeverWritesGitHub(_Base):
    """GitHub is the workspace's (R617): managed in Integrations, never by a project route."""

    def test_a_github_token_is_refused_and_nothing_is_written(self):
        mine = self._conn(secrets={'token': GH_OTHER})
        resp = self._put(github_token=GH_TOKEN, github_repo='acme/renamed')
        self.assertEqual(resp.status_code, 422)
        self.assertIn('Integrations', resp.json()['detail'])
        self.assertEqual([r.pk for r in self._rows()], [mine.pk])
        self.assertEqual(github_token_for(self._fresh()), GH_OTHER)
        self.assertEqual(self._fresh().github_repo, 'acme/app')

    def test_a_blank_github_field_is_no_write_and_no_refusal(self):
        self._conn(secrets={'token': GH_OTHER})
        self.assertEqual(self._put(github_token='', github_repo='acme/renamed').status_code, 200)
        self.assertEqual(github_token_for(self._fresh()), GH_OTHER)

    def test_create_with_a_github_token_is_refused_and_creates_nothing(self):
        from ..models import Project

        resp = self._create(github_token=GH_TOKEN)
        self.assertEqual(resp.status_code, 422)
        self.assertFalse(Project.objects.filter(name='fresh').exists())
        self.assertFalse(Connection.objects.filter(integration=GITHUB).exists())


class TheCreateWizardWritesTheSameRecord(_Base):
    def test_create_writes_the_projects_own_ai_account(self):
        resp = self._create(anthropic_key=ANTH_KEY)
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resolved_anthropic(self._project('fresh')).value, ANTH_KEY)

    def test_create_leaves_no_credential_row_behind_for_an_identity_only_project(self):
        """A project created with nothing but a key gets no `ProjectCredential` row."""
        self._create(anthropic_key=ANTH_KEY)
        project = self._project('fresh')
        self.assertFalse(ProjectCredential.objects.filter(project=project).exists())
        self.assertTrue(
            self.client.get(f'/api/devtools/projects/{project.id}/credentials/').json()[
                'anthropic_set'
            ]
        )

    def test_revalidate_answers_a_connection_only_project_instead_of_404ing_it(self):
        """Revalidate on a project with no `ProjectCredential` row asks the vendor about its
        workspace's GitHub and stamps it, rather than 404ing."""
        row = self._conn(secrets={'token': GH_OTHER})
        self._create()
        project = self._project('fresh')
        self.assertFalse(ProjectCredential.objects.filter(project=project).exists())
        row.public_config = {**row.public_config, VALIDATED_AT: None}
        row.save()

        with (
            patch('devtools.api._validate_github_token', return_value=_gh_ok()),
            patch('devtools.api._validate_anthropic_key', return_value=_anthropic_ok()),
        ):
            resp = self.client.post(f'/api/devtools/projects/{project.id}/credentials/revalidate/')

        self.assertEqual(resp.status_code, 200, resp.content)
        row.refresh_from_db()
        self.assertIsNotNone(row.public_config[VALIDATED_AT], 'revalidate stamped nothing')
        self.assertTrue(resp.json()['github_valid'])
        self.assertFalse(ProjectCredential.objects.filter(project=project).exists())

    def test_the_vendor_keys_still_go_on_the_credential_row(self):
        self._create(provider_keys={'openai': 'sk-o'})
        project = self._project('fresh')
        self.assertEqual(
            ProjectCredential.objects.get(project=project).extra_provider_keys, {'openai': 'sk-o'}
        )

    def _project(self, name):
        from ..models import Project

        return Project.objects.get(name=name)


class TheWireNamesAreNotCosmetic(_Base):
    """django-ninja drops an unknown field silently, so a rename on either schema is a save
    that reports 200 and stores nothing. Shipped desktop shells and the create wizard both
    send these exact names; neither can be upgraded retroactively."""

    def test_both_schemas_still_declare_both_names(self):
        for schema in (CredentialWriteIn, ProjectCreate):
            for field in ('github_token', 'anthropic_key'):
                self.assertIn(field, schema.model_fields, f'{schema.__name__} dropped {field}')

    def test_an_unknown_field_really_is_dropped_in_silence(self):
        """The premise, asserted rather than trusted — it is the only reason the two names
        above are pinned (`github_token` now so it is REFUSED by name, not dropped)."""
        resp = self._put(anthropicKey=ANTH_KEY)
        self.assertEqual(resp.status_code, 200)
        self.assertIsNone(resolved_anthropic(self._fresh()))
