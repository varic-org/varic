"""Shared scaffolding for the `test_stream_dep_*` family: a superuser owner, a
project + runner token, and two ACTIVE streams (A and B) to place tickets in.

A LEAF — it imports nothing from its own family, so no sibling can form a cycle —
and a plain mixin rather than a TransactionTestCase subclass, so nothing here is
collected as a test wherever the name is bound. `reset_sequences` rides the mixin
because every sibling composes it with TransactionTestCase.
"""

from django.contrib.auth.models import User

from ..factories import mkproject
from ..models import DevToolsTicket, RunSession


class StreamDepMixin:
    reset_sequences = True

    def setUp(self):
        from ..models import RunnerToken

        self.RunSession = RunSession
        self.user = User.objects.create_superuser('sdi_user', 'sdi@test.com', 'pw')
        self.project = mkproject(name='X', github_repo='o/r', owner=self.user)
        self.token = RunnerToken.objects.create(project=self.project).token
        self.stream_a = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='A',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
            base_branch='runner/stream-a',
        )
        self.stream_b = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='B',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            merge_state=RunSession.MergeState.IDLE,
            base_branch='runner/stream-b',
        )
        self.client.force_login(self.user)

    # ── helpers ────────────────────────────────────────────────────────────────
    def _make_ticket(self, tid, stream=None, status='queued', prerequisites=None):
        return DevToolsTicket.objects.create(
            id=tid,
            agent='',
            type='feature',
            status=status,
            prerequisites=prerequisites or [],
            what_to_do='do',
            acceptance_criteria=[],
            notes='',
            owner=self.user,
            project=self.project,
            stream=stream,
        )
