"""The branch picker's list — what `/extension/branches/` may say, and what it may not.

WHY IT GETS ITS OWN FILE: this is the second READ across the tenant boundary the extension
token crosses, and unlike `/extension/site/` it makes an OUTBOUND call with the project's
own GitHub credential. So there are two failure families to pin, not one: the boundary
(same opaque 404 as its sibling, asserted byte-for-byte) and the degradation (a fetch that
could not happen must never come back looking like a repo with no branches).

The GitHub call is mocked at `repo_branches.requests.get` — the network seam and nothing
above it, so paging, the 300-branch cap and every error path run for real.

DB-GATED, like its siblings. Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_branches
"""

import os
from contextlib import contextmanager
from unittest.mock import patch

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from cryptography.fernet import Fernet
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.utils import timezone

from devtools import repo_branches
from devtools.factories import give_github, project_connections
from devtools.models import (
    ExtensionToken,
    Project,
    ProjectSiteOrigin,
)
from devtools.models.extension.extension_token import IDLE_TTL

from .test_extension_ingest import ORIGIN
from .test_extension_site import _workspace

BRANCHES_URL = '/api/devtools/extension/branches/'
TOKEN = 'ghp_the_projects_own_token'


class _Page:
    """The slice of `requests.Response` the fetcher actually reads."""

    def __init__(self, status=200, names=()):
        self.status_code = status
        self._names = list(names)

    def json(self):
        return [{'name': n} for n in self._names]


def _full(prefix, count=100):
    return [f'{prefix}-{i}' for i in range(count)]


@override_settings(CREDENTIAL_ENCRYPTION_KEY=Fernet.generate_key().decode())
class _Base(TestCase):
    """A real encrypted credential, not a placeholder blob: this route decrypts it and puts
    it on the wire, so a test that skipped the round trip would not notice the day the
    header stopped carrying the project's own token."""

    def setUp(self):
        repo_branches._repo_branch_cache.clear()
        self.user = User.objects.create(username='designer')
        self.workspace = _workspace(self.user, 'acme')
        self.project = Project.objects.create(
            owner=self.user,
            name='Website redesign',
            github_repo='acme/web-app',
            default_branch='trunk',
            workspace=self.workspace,
        )
        give_github(self.project, TOKEN)
        self.origin_row = ProjectSiteOrigin.objects.create(
            project=self.project, origin=ORIGIN, default_branch='develop', created_by=self.user
        )
        self.token_row, self.token = ExtensionToken.mint(self.user, 'Work Chrome')

    def _get(self, origin=ORIGIN, token=None):
        query = {'origin': origin} if origin is not None else {}
        return self.client.get(
            BRANCHES_URL, query, HTTP_AUTHORIZATION=f'Bearer {token or self.token}'
        )

    def _github(self, *pages):
        """Patch the network seam. Each argument is one `/branches?page=N` reply."""
        return patch.object(repo_branches.requests, 'get', side_effect=list(pages))

    @contextmanager
    def _quiet_5xx(self):
        """Django's default `django.request` logger mails ADMINS on a 5xx, and building that
        mail renders a traceback template the test client instruments — which explodes inside
        `copy.copy(Context)` on Python 3.14. That is a fact about the local interpreter, not
        about this route. `assertLogs` takes the logger's handlers away for the duration,
        which silences it AND asserts the refusal is recorded rather than swallowed."""
        with self.assertLogs('django.request', level='ERROR'):
            yield

    def _list(self, *pages, origin=ORIGIN):
        with self._github(*pages):
            resp = self._get(origin)
        self.assertEqual(resp.status_code, 200, resp.content)
        return resp.json()


class ClaimedSiteTests(_Base):
    def test_the_repos_branches_come_back_with_the_current_target_first(self):
        body = self._list(_Page(names=['main', 'develop', 'feature/nav']))
        self.assertEqual(
            body,
            {
                'branches': ['develop', 'main', 'feature/nav'],
                'default_branch': 'develop',
                'truncated': False,
                # Which question this list answers. Unfiltered is the default reply, and
                # `test_extension_branch_filter` owns the `q` side of it.
                'query': '',
                'match': 'all',
                # 0 is the ABSENCE of a count, not "this repo has no branches": only a
                # search reply can carry an exact one, and `match` says which reply this is.
                'total': 0,
            },
        )

    def test_the_current_target_is_offered_once_and_never_twice(self):
        """It is prepended, and GitHub also lists it. A picker with two `develop` rows makes
        the designer choose between two things that are the same thing."""
        branches = self._list(_Page(names=['develop', 'main']))['branches']
        self.assertEqual(branches.count('develop'), 1)

    def test_a_target_github_has_never_heard_of_is_still_offered(self):
        """The panel says "Opens a PR against develop" before the picker opens. A list that
        omits the branch the panel is showing has no row for "leave it as it is"."""
        self.assertEqual(self._list(_Page(names=['main']))['branches'], ['develop', 'main'])

    def test_the_origins_branch_beats_the_projects(self):
        """Identical precedence to `/extension/site/`: one project serves staging and prod
        from two origins, so the target belongs to the DEPLOYMENT, not the repo. `develop`
        is the origin row's, `trunk` the project's."""
        self.assertEqual(self._list(_Page(names=['main']))['default_branch'], 'develop')

    def test_a_blank_origin_branch_falls_back_to_the_projects(self):
        ProjectSiteOrigin.objects.filter(pk=self.origin_row.pk).update(default_branch='')
        self.assertEqual(self._list(_Page(names=['main']))['default_branch'], 'trunk')

    def test_the_call_carries_this_projects_own_token_and_repo(self):
        """The one assertion that a credential mix-up would trip. The token is decrypted from
        THIS project's row; the URL is built from THIS project's `github_repo`."""
        with self._github(_Page(names=['main'])) as get:
            self.assertEqual(self._get().status_code, 200)
        url, kwargs = get.call_args[0][0], get.call_args[1]
        self.assertIn('/repos/acme/web-app/branches', url)
        self.assertEqual(kwargs['headers']['Authorization'], f'Bearer {TOKEN}')

    def test_a_repo_with_no_branches_is_an_empty_answer_not_a_failure(self):
        """The other half of the honesty rule: GitHub answered, and the answer was nothing.
        200 with only the target in it — never the 502 that "we could not ask" gets."""
        self.assertEqual(
            self._list(_Page(names=[])),
            {
                'branches': ['develop'],
                'default_branch': 'develop',
                'truncated': False,
                'query': '',
                'match': 'all',
                'total': 0,
            },
        )


class DegradationTests(_Base):
    """A fetch that could not happen and a repo with nothing in it must not arrive as the
    same response. The panel shows a different sentence for each, so a silently empty list
    is the one answer this route is not allowed to give."""

    def test_no_github_credential_is_a_409_the_panel_can_read_aloud(self):
        # "No credential" is now the absence of a CONNECTION: `ProjectCredential`
        # survives the consolidation holding app-env and vendor keys, so deleting it
        # would leave the GitHub token exactly where it is (Step 6b).
        project_connections(self.project).delete()
        with self._github(_Page(names=['main'])) as get:
            resp = self._get()
        self.assertEqual(resp.status_code, 409, resp.content)
        self.assertIn('GitHub', resp.json()['detail'])
        get.assert_not_called()

    def test_a_project_with_no_repo_connected_is_the_same_409(self):
        Project.objects.filter(pk=self.project.pk).update(github_repo='')
        self.assertEqual(self._get().status_code, 409)

    def test_github_refusing_is_a_502_and_not_an_empty_list(self):
        with self._github(_Page(status=500)), self._quiet_5xx():
            resp = self._get()
        self.assertEqual(resp.status_code, 502, resp.content)
        self.assertIn('GitHub', resp.json()['detail'])

    def test_a_timeout_is_a_502_and_never_a_500(self):
        with (
            patch.object(repo_branches.requests, 'get', side_effect=OSError('timed out')),
            self._quiet_5xx(),
        ):
            resp = self._get()
        self.assertEqual(resp.status_code, 502, resp.content)

    def test_the_two_failures_do_not_share_a_status(self):
        """Different remedies — "connect GitHub in Varic" versus "try again in a moment" —
        so the panel has to be able to tell them apart without parsing a sentence."""
        with self._github(_Page(status=500)), self._quiet_5xx():
            unreachable = self._get().status_code
        # "No credential" is now the absence of a CONNECTION: `ProjectCredential`
        # survives the consolidation holding app-env and vendor keys, so deleting it
        # would leave the GitHub token exactly where it is (Step 6b).
        project_connections(self.project).delete()
        self.assertNotEqual(unreachable, self._get().status_code)

    def test_a_credential_that_no_longer_decrypts_reads_as_not_connected(self):
        """A blob written under a rotated-away key. The designer cannot fix it and cannot be
        shown a stack trace for it — that part is unchanged.

        WHICH failure it is DID change at Step 4. It used to reach `UNREACHABLE` ("try again
        in a moment") because the gate checked the stored blob and the decrypt blew up
        further down, inside the fetch's own except. The resolver now treats a secret nobody
        can read as one the project does not have — uniformly, on every path, because the
        same resolver is on the claim gate and a raise there 500s every claim (R127). So it
        lands in `NOT_CONNECTED`.

        Both statuses are approximations of "your credential is broken", and neither is the
        sentence a user wants; the reason to prefer this one is that it is the SAME answer
        the run gate, the clone and the build accept give for the same credential. A picker
        that said "unreachable" while everything else said "not connected" was one more
        surface disagreeing about one secret, which is the defect this phase removes."""
        project_connections(self.project).filter(integration='github').update(
            secret_config_enc=b'garbage'
        )
        # 409 is this route's NOT_CONNECTED — the same answer a project with no credential
        # at all gets, two tests above. No `_quiet_5xx`: there is no 5xx to quieten any
        # more, and that is the improvement, not an incidental detail of the assertion.
        self.assertEqual(self._get().status_code, 409)

    def test_a_page_that_fails_mid_fetch_returns_what_arrived_marked_incomplete(self):
        """100 branches in hand and page 2 gone is not a failure — it is a short list, and
        `truncated` is what stops the panel implying it is the whole repo."""
        body = self._list(_Page(names=_full('a')), _Page(status=502))
        self.assertTrue(body['truncated'])
        self.assertEqual(len(body['branches']), 101)


class TruncationTests(_Base):
    """`truncated` exists so the panel can say "showing the first N" instead of implying the
    list is complete. It is wrong in both directions: a false negative hides branches, a
    false positive nags on every repo."""

    def test_three_full_pages_hit_the_cap_and_say_so(self):
        body = self._list(_Page(names=_full('a')), _Page(names=_full('b')), _Page(names=_full('c')))
        self.assertTrue(body['truncated'])
        self.assertEqual(len(body['branches']), repo_branches.MAX_BRANCHES + 1)

    def test_a_short_last_page_means_the_list_is_whole(self):
        body = self._list(_Page(names=_full('a')), _Page(names=_full('b', 40)))
        self.assertFalse(body['truncated'])
        self.assertEqual(len(body['branches']), 141)

    def test_the_fetch_stops_at_the_cap_and_does_not_keep_paging(self):
        pages = [_Page(names=_full(p)) for p in 'abcd']
        with self._github(*pages) as get:
            self.assertEqual(self._get().status_code, 200)
        self.assertEqual(get.call_count, repo_branches.MAX_PAGES)


class LiveCallTests(_Base):
    """The picker is opened by a human who wants today's branches — the analog of a `git
    fetch`. The 5-minute cache the streams picker reads is deliberately bypassed here, so a
    branch cut a minute ago is in the list the first time it is asked for."""

    def test_opening_the_picker_twice_asks_github_twice(self):
        first = self._list(_Page(names=['main']))
        with self._github(_Page(names=['main', 'release/2.0'])) as get:
            second = self._get()
        self.assertEqual(get.call_count, 1)
        self.assertIn('release/2.0', second.json()['branches'])
        self.assertNotIn('release/2.0', first['branches'])


class OpaqueBoundaryTests(_Base):
    """404 for BOTH "nobody claimed it" and "claimed by a project you cannot see", and the
    two must be INDISTINGUISHABLE — api.py's house rule, and the same sentence
    `/extension/site/` and `/extension/builds/` refuse with."""

    def setUp(self):
        super().setUp()
        self.rival = User.objects.create(username='rival')
        rival_ws = _workspace(self.rival, 'rival')
        self.rival_project = Project.objects.create(
            owner=self.rival, name='Rival Secret App', github_repo='r/secret', workspace=rival_ws
        )
        ProjectSiteOrigin.objects.create(
            project=self.rival_project, origin='https://rival.example.com'
        )

    def test_another_workspaces_claim_is_404_and_names_nothing(self):
        with self._github(_Page(names=['main'])) as get:
            resp = self._get('https://rival.example.com')
        self.assertEqual(resp.status_code, 404, resp.content)
        body = resp.content.decode()
        for secret in ('Rival Secret App', 'r/secret', 'rival', str(self.rival_project.id)):
            self.assertNotIn(secret, body)
        # A refusal that still called GitHub would leak the answer through timing, and would
        # spend the rival project's rate limit on a stranger.
        get.assert_not_called()

    def test_an_unclaimed_origin_answers_byte_for_byte_the_same(self):
        theirs = self._get('https://rival.example.com')
        nobodys = self._get('https://nobody.example.com')
        self.assertEqual(nobodys.status_code, 404)
        self.assertEqual(nobodys.content, theirs.content)

    def test_the_refusal_is_the_same_sentence_the_site_probe_uses(self):
        resp = self._get('https://nobody.example.com')
        site = self.client.get(
            '/api/devtools/extension/site/',
            {'origin': 'https://nobody.example.com'},
            HTTP_AUTHORIZATION=f'Bearer {self.token}',
        )
        self.assertEqual(resp.json()['detail'], site.json()['detail'])

    def test_a_soft_deleted_projects_surviving_claim_is_404(self):
        Project.objects.filter(pk=self.project.pk).update(deleted_at=timezone.now())
        resp = self._get()
        self.assertEqual(resp.status_code, 404, resp.content)
        self.assertEqual(resp.content, self._get('https://nobody.example.com').content)


class TokenTests(_Base):
    """401, not 404. A dead credential and an unclaimed site are different problems and the
    panel shows different UI for them — "sign in again" versus "connect this site"."""

    HOUR = timezone.timedelta(hours=1)

    def _age(self, **fields):
        ExtensionToken.objects.filter(pk=self.token_row.pk).update(**fields)

    def test_no_token_at_all_is_401(self):
        self.assertEqual(self.client.get(BRANCHES_URL, {'origin': ORIGIN}).status_code, 401)

    def test_a_revoked_token_is_401(self):
        self._age(revoked_at=timezone.now())
        self.assertEqual(self._get().status_code, 401)

    def test_an_expired_token_is_401(self):
        self._age(expires_at=timezone.now() - self.HOUR)
        self.assertEqual(self._get().status_code, 401)

    def test_a_token_idle_past_the_ttl_is_401(self):
        self._age(created_at=timezone.now() - IDLE_TTL - self.HOUR)
        self.assertEqual(self._get().status_code, 401)

    def test_a_deactivated_users_token_is_401(self):
        self.user.is_active = False
        self.user.save(update_fields=['is_active'])
        self.assertEqual(self._get().status_code, 401)

    def test_an_unknown_token_is_401(self):
        self.assertEqual(self._get(token='nope-not-a-token').status_code, 401)

    def test_an_unauthenticated_call_never_reaches_github(self):
        with patch.object(repo_branches.requests, 'get') as get:
            self.client.get(BRANCHES_URL, {'origin': ORIGIN})
        get.assert_not_called()


class GarbageOriginTests(_Base):
    """404, never a 500. Whatever `location.origin` returned on whatever page is what
    arrives here."""

    def test_a_missing_param_is_404(self):
        self.assertEqual(self._get(origin=None).status_code, 404)

    def test_junk_spellings_are_404(self):
        for origin in ('', '   ', 'app.example.com', 'https://', 'ftp://app.example.com', 'null'):
            with self.subTest(origin=repr(origin)):
                self.assertEqual(self._get(origin).status_code, 404)

    def test_a_non_numeric_port_is_404_not_a_valueerror(self):
        self.assertEqual(self._get('https://h:abc').status_code, 404)

    def test_a_browser_spelling_of_the_claim_still_finds_it(self):
        """`location.origin` is not always the string a human typed into Settings —
        `resolve_origin` normalizes, and this is the proof this route uses it."""
        body = self._list(_Page(names=['main']), origin=ORIGIN.upper() + '/')
        self.assertEqual(body['default_branch'], 'develop')
