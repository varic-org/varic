"""Who may read the ops console, what they see there, and that nothing may be written.

The auth boundary is the critical seam: this namespace exposes EVERY workspace's
boxes and work, so anonymous, non-staff and the per-project RunnerToken must all bounce off it — while a staff user genuinely does see
across project lines. The read-only invariant is the same boundary from the other
side: an ops route that accepted a write would be a cross-project mutation surface.
"""

from django.contrib.auth.models import User
from django.test import TestCase

from devtools.models import RunnerToken

from ..harness_ops import ALL_OPS_PATHS, make_project

# ══════════════════════════════════════════════════════════════════════════
#  AUTH BOUNDARY — the critical seam
# ══════════════════════════════════════════════════════════════════════════


class OpsAuthBoundaryTest(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('staffer', 'staff@x.com', 'pw', is_staff=True)
        self.normal = User.objects.create_user('joe', 'joe@x.com', 'pw', is_staff=False)
        self.owner = User.objects.create_user('owner', 'o@x.com', 'pw')
        self.project = make_project(self.owner, name='Acme')
        self.token = RunnerToken.objects.create(project=self.project).token

    # ── 1. anonymous ──────────────────────────────────────────────────────────
    def test_anonymous_rejected_on_every_endpoint(self):
        for path in ALL_OPS_PATHS:
            r = self.client.get(path)
            self.assertIn(
                r.status_code,
                (401, 403),
                f'{path}: anonymous got {r.status_code}, expected 401/403',
            )
            self.assertNotEqual(r.status_code, 200, f'{path}: anonymous LEAKED data')

    # ── 2. authenticated non-staff ──────────────────────────────────────────────
    def test_non_staff_rejected_on_every_endpoint(self):
        self.client.force_login(self.normal)
        for path in ALL_OPS_PATHS:
            r = self.client.get(path)
            self.assertIn(r.status_code, (401, 403), f'{path}: non-staff got {r.status_code}')
            self.assertNotEqual(r.status_code, 200, f'{path}: NON-STAFF LEAKED cross-project data')

    # ── 3. staff allowed ────────────────────────────────────────────────────────
    def test_staff_allowed_on_every_endpoint(self):
        self.client.force_login(self.staff)
        for path in ALL_OPS_PATHS:
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, f'{path}: staff got {r.status_code}: {r.content}')

    # ── 4. runner token must NOT authenticate against /ops/ ──────────────────────
    def test_runner_token_rejected(self):
        """The per-project RunnerToken authenticates devtools runner endpoints.
        It must be worthless against /ops/."""
        hdr = {'HTTP_AUTHORIZATION': f'Bearer {self.token}'}
        for path in ALL_OPS_PATHS:
            r = self.client.get(path, **hdr)
            self.assertIn(
                r.status_code, (401, 403), f'{path}: RUNNER TOKEN got {r.status_code} — AUTH BYPASS'
            )
            self.assertNotEqual(
                r.status_code, 200, f'{path}: RUNNER TOKEN LEAKED data — AUTH BYPASS'
            )


# ══════════════════════════════════════════════════════════════════════════
#  READ-ONLY — nothing on /ops/ may write
# ══════════════════════════════════════════════════════════════════════════

# Every staff session here acts across every tenant, so a write appearing here is a decision,
# not a drive-by.


class OpsReadOnlyTest(TestCase):
    def test_no_mutation_routes(self):
        """Walk the ops NinjaAPI; every operation must be a GET."""
        from config.urls import ops_api

        found = set()
        for _prefix, router in ops_api._routers:
            for path, path_view in router.path_operations.items():
                for op in path_view.operations:
                    for m in op.methods:
                        if m.upper() != 'GET':
                            found.add((m.upper(), path))
        self.assertEqual(found, set(), f'cross-project write route(s) on /ops/: {found}')
