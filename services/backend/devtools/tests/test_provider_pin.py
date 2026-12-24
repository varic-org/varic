"""Project.provider_pin round-trips through the cloud API.

The desktop orchestrator stores an explicit provider choice per project
(store.Project.provider_pin) and its web API forwards it for cloud projects.
Before migration 0082 the backend had no such field, so django-ninja's
extra='ignore' silently dropped it with a 200 — the user believed they pinned a
provider while cloud kept its own rules (the exact accept-then-discard pattern
web_schemas.py forbids for workspace_id). These tests pin: stored, returned,
validated against the catalog provider set, clearable, and untouched when absent.

DB-GATED: Django TestCases needing the Postgres `db` host (docker compose).

Run:
    cd backend && DJANGO_SETTINGS_MODULE=config.settings \
        ../.venv/bin/python -m unittest devtools.tests.test_provider_pin -v
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

import json

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.models import Project, Workspace, WorkspaceMembership

from ..factories import repos_listed, vendor_model


def _workspace_for(user):
    ws, _ = Workspace.objects.get_or_create(
        slug=f'ws-{user.id}',
        defaults={'name': f"{user.username}'s workspace", 'created_by': user},
    )
    WorkspaceMembership.objects.get_or_create(
        workspace=ws,
        user=user,
        defaults={
            'role': WorkspaceMembership.Role.OWNER,
            'status': WorkspaceMembership.Status.ACTIVE,
        },
    )
    return ws


class ProviderPinPatchTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user('pp_u', 'pp@t.com', 'pw')
        self.project = Project.objects.create(
            owner=self.user,
            workspace=_workspace_for(self.user),
            name='p',
            github_repo='o/p',
        )
        self.client.force_login(self.user)

    def _patch(self, body):
        return self.client.patch(
            f'/api/devtools/projects/{self.project.id}/',
            data=json.dumps(body),
            content_type='application/json',
        )

    def test_patch_stores_and_returns_the_pin(self):
        resp = self._patch({'provider_pin': 'openai'})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['provider_pin'], 'openai')
        self.project.refresh_from_db()
        self.assertEqual(self.project.provider_pin, 'openai')

    def test_patch_rejects_an_unknown_provider(self):
        resp = self._patch({'provider_pin': 'grok'})
        self.assertEqual(resp.status_code, 400, resp.content)
        self.project.refresh_from_db()
        self.assertEqual(self.project.provider_pin, '', "a typo'd pin must never be stored")

    def test_patch_rejects_the_endpoint_vendor_with_the_cure_named(self):
        """Cloud stores no server connection at all, and even on the plane that does,
        no resolver reads an `endpoint` pin — it would fall through to credential
        inference and spend the Anthropic key on a project that asked for its own box.
        Refused, and NOT as a typo: the vendor is real, so the sentence points at the
        picker rather than at a spelling the user got right."""
        resp = self._patch({'provider_pin': 'endpoint'})
        self.assertEqual(resp.status_code, 400, resp.content)
        detail = resp.json()['detail']
        self.assertNotIn('Unknown provider', detail)
        self.assertIn('picker', detail)
        self.project.refresh_from_db()
        self.assertEqual(self.project.provider_pin, '')

    def test_empty_string_clears_back_to_inference(self):
        self.project.provider_pin = 'openai'
        self.project.save(update_fields=['provider_pin'])
        resp = self._patch({'provider_pin': ''})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['provider_pin'], '')
        self.project.refresh_from_db()
        self.assertEqual(self.project.provider_pin, '')

    def test_absent_field_leaves_the_pin_alone(self):
        self.project.provider_pin = 'openai'
        self.project.save(update_fields=['provider_pin'])
        resp = self._patch({'name': 'renamed'})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['provider_pin'], 'openai')


class ProviderPinCreateTests(TestCase):
    def setUp(self):
        repos_listed(self)
        self.user = User.objects.create_user('pc_u', 'pc@t.com', 'pw')
        _workspace_for(self.user)
        self.client.force_login(self.user)

    def _create(self, body):
        return self.client.post(
            '/api/devtools/projects/',
            data=json.dumps(body),
            content_type='application/json',
        )

    def test_create_stores_and_returns_the_pin(self):
        resp = self._create({'name': 'n', 'github_repo': 'o/r', 'provider_pin': 'anthropic'})
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertEqual(body['provider_pin'], 'anthropic')
        self.assertEqual(Project.objects.get(id=body['id']).provider_pin, 'anthropic')

    def test_create_rejects_an_unknown_provider_and_creates_nothing(self):
        before = Project.objects.count()
        resp = self._create({'name': 'n', 'github_repo': 'o/r', 'provider_pin': 'grok'})
        self.assertEqual(resp.status_code, 400, resp.content)
        self.assertEqual(Project.objects.count(), before)

    def test_create_without_a_pin_defaults_to_inference(self):
        resp = self._create({'name': 'n2', 'github_repo': 'o/r2'})
        self.assertEqual(resp.status_code, 200, resp.content)
        self.assertEqual(resp.json()['provider_pin'], '')


class CloudChatPinGateTest(TestCase):
    """Architect ship-gate 2: cloud chat has NO runtime dispatch — it always runs
    the Anthropic client on the owner's Anthropic credential. So a project pinned
    to another provider must be refused at the door: accepting the turn would
    spend a credential the owner explicitly chose against, which is the named security
    hole alive on the cloud lane.

    STILL TRUE after cloud resolution landed (2026-08-12, parity §5.1). That change
    made the CLAIM path provider-aware and taught chat to resolve its empty-model
    default per provider; it did NOT give chat a non-Anthropic way to execute, and
    inventing one was explicitly out of scope. The refusal comes out when a cloud
    runtime seam exists — see test_project_model.py for what does resolve."""

    def setUp(self):
        self.user = User.objects.create_user('pin-chat', password='x')
        self.client.force_login(self.user)
        self.project = Project.objects.create(
            owner=self.user,
            workspace=_workspace_for(self.user),
            name='p',
            github_repo='o/r',
            model=vendor_model('anthropic'),
        )

    def _chat(self):
        return self.client.post(
            f'/api/devtools/chat/stream/?project_id={self.project.id}',
            data=json.dumps({'message': 'hi'}),
            content_type='application/json',
        )

    def test_openai_pinned_project_is_refused_with_the_reason(self):
        self.project.provider_pin = 'openai'
        self.project.save(update_fields=['provider_pin'])
        resp = self._chat()
        self.assertEqual(resp.status_code, 400, resp.content)
        body = resp.json().get('detail', '')
        self.assertIn('OpenAI', body)
        self.assertNotIn('Traceback', body)

    def test_anthropic_pin_and_no_pin_still_chat(self):
        """The gate must ONLY bite the wrong-vendor pin — a 400 here would be a
        regression for every existing cloud project."""
        for pin in ('', 'anthropic'):
            self.project.provider_pin = pin
            self.project.save(update_fields=['provider_pin'])
            resp = self._chat()
            # Anything but the pin-refusal 400: the unconfigured test project may
            # legitimately fail later (no credential), but never on the pin.
            if resp.status_code == 400:
                self.assertNotIn('was not set up with', resp.json().get('detail', ''))
