"""A chat Review on a CLOUD project: it reads GitHub's compare of the pushed branch.

    infra/scripts/backend_tests_sqlite.sh devtools.tests.test_chat_review_cloud
    infra/scripts/backend_tests.sh devtools.tests.test_chat_review_cloud

The cloud Changes pane shows GitHub's three-dot compare, so that is what a cloud Review
reads -- through the same reader, the same cache and the same refusals. GitHub is the
patched `GitHubClient` of `github_compare_harness`; nothing touches the network. Pinned:

  * the files and the patch are the compare's, asked in the right DIRECTION;
  * a whole review costs one GitHub call, and never starts on a cached compare;
  * a branch that moves mid-review stops the reading;
  * what GitHub cannot read is refused before anything is written, in the pane's words;
  * a file GitHub would not render is never evidence of a review.
"""

from django.contrib.auth.models import User
from django.test import TestCase
from ninja.errors import HttpError

from agentbuilder.integrations.github import GitHubAccessError

from .. import api as devtools_api
from .. import chat_review
from ..chat_review_harness import fence, frames, on_a_key, review
from ..factories import mkproject
from ..github_compare_harness import _compare, _file, mock_github
from ..models import DevToolsConversation, DevToolsMessage, Project, RunSession

A, IMG = 'src/a.py', 'img.png'
HUNK = '@@ -1 +1 @@\n-x = 1\n+x = 2'
FILES = [_file(A, patch_text=HUNK), _file('b.py', 'added', 3, 0), _file(IMG, patch_text=None)]


class ACloudReview(TestCase):
    def setUp(self):
        devtools_api._stream_compare_cache.clear()
        self.user = User.objects.create_user('owner@example.com', password='x')
        self.client.force_login(self.user)
        self.project = mkproject(
            owner=self.user, name='P', github_repo='octo/hello', default_branch='main'
        )
        self.stream = RunSession.objects.create(
            owner=self.user,
            project=self.project,
            name='S',
            auto_close=False,
            status=RunSession.Status.ACTIVE,
            base_branch='runner/feat/cloud-s1',
        )

    def pane(self):
        return self.client.get(
            f'/api/devtools/streams/{self.stream.id}/changes/', {'project_id': self.project.id}
        ).json()

    def test_a_cloud_review_reads_the_compare_the_changes_pane_shows_and_lands_its_card(self):
        github = mock_github(self, _compare(FILES))
        model = on_a_key(
            self, self.project, ('get_diff', {}), ('get_diff', {'path': A}), fence(1, [A])
        )
        res = review(self)
        self.assertEqual(res.status_code, 200, getattr(res, 'content', b''))
        done = frames(res)[-1]
        summary, patch = model.results()
        listed = [line.split()[1] for line in summary.splitlines() if line.startswith('  ')]
        self.assertEqual(listed, [f['path'] for f in self.pane()['files']])
        self.assertIn(HUNK, patch)
        # The direction trap: base = the branch it ships into, head = the WORK branch.
        github.return_value.compare.assert_called_with('octo/hello', 'main', 'runner/feat/cloud-s1')
        self.assertEqual(
            done.get('review'),
            {'review_id': done['message_id'], 'findings': 1, 'files_reviewed': [A]},
        )

    def test_a_review_costs_one_github_call(self):
        github = mock_github(self, _compare(FILES))
        on_a_key(
            self,
            self.project,
            ('get_diff', {}),
            ('get_diff', {'path': A}),
            ('get_diff', {'path': 'b.py'}),
            fence(0, [A]),
        )
        frames(review(self))
        self.assertEqual(github.return_value.compare.call_count, 1)

    def test_a_review_never_starts_on_a_stale_compare(self):
        github = mock_github(self, _compare(FILES, head_sha='old'))
        self.assertEqual(self.pane()['head_sha'], 'old')  # the pane filled the cache
        github.return_value.compare.return_value = _compare(FILES, head_sha='new')
        model = on_a_key(self, self.project, ('get_diff', {'path': A}), fence(1, [A]))
        done = frames(review(self))[-1]
        self.assertEqual(github.return_value.compare.call_count, 2)
        self.assertIn(HUNK, model.results()[0])
        self.assertIn('review', done)

    def test_a_cloud_branch_that_moves_mid_review_stops_the_reading(self):
        github = mock_github(self, _compare(FILES, head_sha='first'))

        def the_cache_expires_and_the_branch_has_moved():
            devtools_api._stream_compare_cache.clear()
            github.return_value.compare.return_value = _compare(FILES, head_sha='second-sha')
            return ('get_diff', {'path': A})

        model = on_a_key(
            self,
            self.project,
            ('get_diff', {}),
            the_cache_expires_and_the_branch_has_moved,
            'Stopped.',
        )
        frames(review(self))
        stale = model.results()[1]
        self.assertTrue(stale.startswith('[stale]'), stale)
        self.assertIn('second-sha', stale)
        self.assertNotIn('x = 2', stale)

    def test_what_github_cannot_read_is_refused_with_its_own_sentence(self):
        model = on_a_key(self, self.project, fence(0, []))
        no_repo = 'No GitHub repository is connected to this project'
        cases = (
            ('no repository', None, no_repo),
            (
                'github refuses',
                GitHubAccessError('GitHub could not find that branch.'),
                'find that',
            ),
            ('no sign-in', HttpError(409, 'Connect GitHub to read this.'), 'Connect GitHub'),
        )
        for name, failure, says in cases:
            with self.subTest(name):
                devtools_api._stream_compare_cache.clear()
                if failure is None:
                    Project.objects.filter(pk=self.project.pk).update(github_repo='')
                    github = mock_github(self, _compare(FILES))
                else:
                    Project.objects.filter(pk=self.project.pk).update(github_repo='octo/hello')
                    github = mock_github(self, _compare(FILES))
                    github.return_value.compare.side_effect = failure
                pane = self.pane()
                res = review(self)
                self.assertEqual(res.status_code, 400, getattr(res, 'content', b''))
                self.assertEqual(res.json()['detail'], f'{chat_review.UNREADABLE} {pane["detail"]}')
                self.assertIn(says, pane['detail'])
                self.assertEqual(DevToolsConversation.objects.count(), 0)
                self.assertEqual(DevToolsMessage.objects.count(), 0)
                self.assertEqual(model.asked, [])

    def test_a_file_github_would_not_render_is_empty_not_evidence(self):
        mock_github(self, _compare(FILES))
        model = on_a_key(self, self.project, ('get_diff', {'path': IMG}), fence(1, [IMG]))
        done = frames(review(self))[-1]
        self.assertTrue(model.results()[0].startswith('[empty]'), model.results())
        self.assertNotIn('review', done)
