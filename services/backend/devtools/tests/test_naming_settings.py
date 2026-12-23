"""FB-5 Phase 3, cloud plane: the two naming settings end to end.

`orchestrator/tests/test_branch_naming_templates.py` pins the RENDERER and that both copies
agree. This file pins the wiring on the backend: that the settings round-trip through the
PATCH, that a refusal names its field, that a stream created after the template is set is
named by it, that an already-minted name is never rewritten, and that the preview endpoint
answers.

The local twin is `orchestrator/tests/test_naming_settings.py` — the two must stay in step,
because a plane that accepts what the other refuses is the divergence D4 exists to prevent.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from ..factories import mkproject
from ..harness.no_chat import without_chat
from ..models import RunSession


class NamingSettingsTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_superuser('nm_user', 'nm@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.client.force_login(self.user)
        without_chat(self)

    def _patch(self, **fields):
        """Naming is the workspace's: Workspace settings › Naming saves every field at once."""
        return self.client.put(
            f'/api/devtools/workspaces/{self.project.workspace_id}/naming/',
            data=fields,
            content_type='application/json',
        )

    def _saved(self, field='branch_template'):
        self.project.workspace.refresh_from_db()
        return getattr(self.project.workspace, field)

    def _create_stream(self, name, **extra):
        return self.client.post(
            f'/api/devtools/streams/?project_id={self.project.id}',
            data={'name': name, **extra},
            content_type='application/json',
        )

    # ── the setting itself ────────────────────────────────────────────────────
    def test_the_templates_round_trip_through_the_patch(self):
        r = self._patch(branch_template='ENG/{slug}-{id}', pr_title_template='{ticket}: {title}')
        self.assertEqual(r.status_code, 200, r.content)
        self.assertEqual(r.json()['branch_template'], 'ENG/{slug}-{id}')
        self.assertEqual(r.json()['pr_title_template'], '{ticket}: {title}')
        self.assertEqual(self._saved(), 'ENG/{slug}-{id}')
        # The project reads it, and cannot set its own.
        out = self.client.get(f'/api/devtools/projects/{self.project.id}/').json()
        self.assertEqual(out['branch_template'], 'ENG/{slug}-{id}')

    def test_the_default_is_blank_and_blank_is_the_reset(self):
        """Blank means inherit — the `provider_pin` / `preview_screens` posture, and no
        migration ever writes today's literal default into a row. Writing it in would freeze
        it for every existing project and make any future default change unshippable."""
        self.assertEqual(self._saved(), '')
        self._patch(branch_template='ENG/{slug}-{id}')
        self.assertEqual(self._patch(branch_template='').json()['branch_template'], '')

    def test_a_refused_template_names_its_field_and_stores_nothing(self):
        """Without `field` the settings pane can only show a page-level error and the user
        guesses which of the two inputs is wrong."""
        r = self._patch(branch_template='{tikcet}/{slug}')
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()['field'], 'branch_template')
        self.assertIn('{ticket}', r.json()['detail'])
        self.assertEqual(self._saved(), '')

    def test_a_refused_pr_title_template_names_the_other_field(self):
        r = self._patch(pr_title_template='{titel}: {slug}')
        self.assertEqual(r.status_code, 422, r.content)
        self.assertEqual(r.json()['field'], 'pr_title_template')

    def test_a_template_that_only_overflows_in_cloud_is_refused_on_both_planes(self):
        """`base_branch` is a 200-char Postgres column and unbounded SQLite TEXT locally, so
        a long template that saved on the desktop and 500'd here would be one project with a
        working desktop and a cloud that dies on every stream it creates. The refusal names
        the WORST-CASE render, not the sample, or the user shortens by 3 and is still broken.
        """
        r = self._patch(branch_template='{slug}-{ticket}-{date}-' + 'x' * 150 + '-{id}')
        self.assertEqual(r.status_code, 422, r.content)
        self.assertIn('200', r.json()['detail'])

    # ── the mint ──────────────────────────────────────────────────────────────
    def test_a_stream_created_after_the_template_is_set_is_named_by_it(self):
        self._patch(branch_template='ENG/{slug}-{id}')
        body = self._create_stream('Checkout redesign').json()
        self.assertEqual(body['base_branch'], f'ENG/checkout-redesign-s{body["id"]}')

    def test_an_empty_template_mints_the_default_name(self):
        """The default name, for every project that never opens the pane."""
        body = self._create_stream('Checkout redesign').json()
        self.assertEqual(body['base_branch'], f'runner/feat/checkout-redesign-s{body["id"]}')

    def test_an_already_minted_branch_is_never_rewritten(self):
        """R224: every mint site is guarded on the branch being unset and every consumer
        reads the stored value, so editing the template affects the NEXT stream only."""
        before = self._create_stream('Checkout redesign').json()
        self._patch(branch_template='ENG/{slug}-{id}')
        stream = RunSession.objects.get(id=before['id'])
        self.assertEqual(stream.base_branch, before['base_branch'])
        self.assertTrue(stream.base_branch.startswith('runner/'))

    # ── the preview ───────────────────────────────────────────────────────────
    def test_the_preview_endpoint_renders_both_fields(self):
        r = self.client.post(
            f'/api/devtools/workspaces/{self.project.workspace_id}/naming/preview/',
            data={'branch_template': 'ENG/{slug}', 'pr_title_template': '{type}: {title}'},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 200, r.content)
        body = r.json()
        self.assertTrue(body['branch']['rendered'].startswith('ENG/checkout-redesign'))
        self.assertTrue(body['branch']['id_auto_appended'])
        self.assertEqual(body['pr_title']['rendered'], 'feat: Checkout redesign')
        self.assertEqual(body['defaults']['branch'], 'runner/{type}/{slug}-{id}')
        self.assertEqual(len(body['variables']), 6)

    def test_the_preview_needs_workspace_membership(self):
        """A route that skips the membership check teaches the next person that this router's
        routes sometimes do not need one."""
        other = User.objects.create_user('nm_other', 'nm2@test.com', 'pw')
        self.client.force_login(other)
        r = self.client.post(
            f'/api/devtools/workspaces/{self.project.workspace_id}/naming/preview/',
            data={'branch_template': ''},
            content_type='application/json',
        )
        self.assertEqual(r.status_code, 404, r.content)
        self.assertEqual(self._patch(branch_template='X/{slug}').status_code, 404)
        url = f'/api/devtools/workspaces/{self.project.workspace_id}/naming/'
        self.assertEqual(self.client.get(url).status_code, 404)
