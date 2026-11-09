"""`PATCH /projects/{id}/` writes only the columns the request changed.

It used to save the whole row, which writes every column back as it was when the request
READ it. Two things were lost that way:

  * another PATCH that landed in between -- a rename racing `model_access=api_key` put the
    choice back to `subscription`;
  * the project's ticket counter -- a rename racing a ticket create rewound
    `general_ticket_seq`, and the next ticket took an id that already existed and failed on
    the unique constraint (a 500).

The race is made deterministic here: the other writer lands between this request's read and
its save.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_project_patch_fields
"""

from datetime import timedelta
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import TestCase, tag
from django.utils import timezone

from .. import api
from ..factories import mkproject
from ..models import Project


@tag('desktop')
class APatchSavesOnlyWhatItChanged(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('pf', 'pf@test.com', 'pw')
        self.client.force_login(self.user)
        self.project = mkproject(
            owner=self.user, name='before', execution_mode='local', model_access='subscription'
        )

    def patch_while(self, body, meanwhile):
        """PATCH `body`, with `meanwhile()` committed by somebody else after this request
        has read the row and before it saves."""
        real = api.get_owned_project_or_404

        def read_then_lose_the_race(request, project_id):
            project = real(request, project_id)
            meanwhile()
            return project

        with patch('devtools.api.get_owned_project_or_404', side_effect=read_then_lose_the_race):
            return self.client.patch(
                f'/api/devtools/projects/{self.project.id}/', body, content_type='application/json'
            )

    def set(self, **columns):
        return lambda: Project.objects.filter(pk=self.project.pk).update(**columns)

    def new_ticket(self):
        body = {
            'type': 'feature',
            'prerequisites': [],
            'what_to_do': 'do',
            'acceptance_criteria': ['x'],
            'notes': '',
        }
        url = f'/api/devtools/tickets/?project_id={self.project.id}'
        resp = self.client.post(url, body, content_type='application/json')
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()['id']

    def test_a_rename_does_not_put_back_a_choice_made_meanwhile(self):
        resp = self.patch_while({'name': 'after'}, self.set(model_access='api_key'))
        self.assertEqual(resp.status_code, 200, resp.content)
        self.project.refresh_from_db()
        self.assertEqual((self.project.name, self.project.model_access), ('after', 'api_key'))

    def test_a_rename_does_not_rewind_the_ticket_counter(self):
        first = self.new_ticket()
        made = []
        resp = self.patch_while({'name': 'after'}, lambda: made.append(self.new_ticket()))
        self.assertEqual(resp.status_code, 200, resp.content)
        self.project.refresh_from_db()
        self.assertEqual((self.project.name, self.project.general_ticket_seq), ('after', 2))
        # The next id is a new one. Rewound, it was the second ticket's again: a 500.
        self.assertEqual(len({first, made[0], self.new_ticket()}), 3)

    def test_the_change_itself_is_saved_and_stamps_the_row(self):
        old = timezone.now() - timedelta(days=1)
        Project.objects.filter(pk=self.project.pk).update(updated_at=old)
        resp = self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            {'name': 'after', 'model_access': 'api_key', 'default_branch': 'trunk'},
            content_type='application/json',
        )
        self.assertEqual(resp.status_code, 200, resp.content)
        self.project.refresh_from_db()
        self.assertEqual(
            (self.project.name, self.project.model_access, self.project.default_branch),
            ('after', 'api_key', 'trunk'),
        )
        self.assertGreater(self.project.updated_at, old)

    def test_a_patch_that_changes_nothing_writes_nothing(self):
        old = timezone.now() - timedelta(days=1)
        Project.objects.filter(pk=self.project.pk).update(updated_at=old)
        resp = self.patch_while({'name': 'before'}, self.set(model_access='api_key'))
        self.assertEqual(resp.status_code, 200, resp.content)
        self.project.refresh_from_db()
        self.assertEqual((self.project.updated_at, self.project.model_access), (old, 'api_key'))
