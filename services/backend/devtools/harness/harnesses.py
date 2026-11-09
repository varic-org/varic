"""Shared scaffolding for the `test_harnesses_*` family: a logged-in owner with a
project + runner token, and a factory for a custom (non-builtin) harness row.

A LEAF — it imports nothing from its own family, so no sibling can form a cycle —
and a plain mixin rather than a TestCase subclass, so nothing here is collected as
a test wherever the name is bound.
"""

from django.contrib.auth.models import User

from ..factories import mkproject
from ..models import DevToolsHarness, RunnerToken


class HarnessMixin:
    def setUp(self):
        self.user = User.objects.create_user('ht_user', 'ht@test.com', 'pw')
        self.project = mkproject(name='Y', github_repo='o/s', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token
        self.client.force_login(self.user)

    def _make_custom(self, owner=None, **kwargs):
        defaults = dict(
            name='Custom',
            worker_model='claude-haiku-4-5-20251001',
            review_model='claude-sonnet-4-6',
        )
        defaults.update(kwargs)
        import uuid as _uuid

        return DevToolsHarness.objects.create(
            id=_uuid.uuid4().hex,
            owner=owner or self.user,
            **defaults,
        )
