"""M2 — GitHub connector, with the HTTP layer mocked (no token, no network)."""

from django.test import SimpleTestCase

from agentbuilder.integrations import REGISTRY, BlastRadius, Tier
from agentbuilder.integrations.github import (
    DIFF_ACCEPT,
    REPLY_MARK,
    GitHubAccessError,
    GitHubClient,
    GitHubConnector,
    GitHubError,
    GitHubMergeConflict,
)


class _FakeResp:
    def __init__(self, status_code, text='', json_data=None):
        self.status_code = status_code
        self.text = text
        self._json = json_data

    def json(self):
        return self._json


class _FakeSession:
    """Records calls and replays queued responses."""

    def __init__(self, get=None, post=None):
        self._get = get
        self._post = post
        self.get_calls = []
        self.post_calls = []

    def get(self, url, headers=None, timeout=None):
        self.get_calls.append({'url': url, 'headers': headers})
        return self._get

    def post(self, url, headers=None, json=None, timeout=None):
        self.post_calls.append({'url': url, 'headers': headers, 'json': json})
        return self._post


class ManifestTests(SimpleTestCase):
    def test_github_registered_with_capabilities(self):
        gh = REGISTRY.get('github')
        self.assertIsNotNone(gh.trigger('pr.opened'))
        self.assertIsNotNone(gh.source('pr.diff'))
        self.assertIsNotNone(gh.source('repo'))
        action = gh.action('post_comment')
        self.assertEqual(action.blast_radius, BlastRadius.REVERSIBLE)
        self.assertEqual(action.tier, Tier.PROPOSE)  # v1 invariant
        review = gh.action('post_review')
        self.assertIsNotNone(review)
        self.assertEqual(review.blast_radius, BlastRadius.REVERSIBLE)


class ClientTests(SimpleTestCase):
    def test_get_pr_diff_uses_diff_accept_and_returns_text(self):
        diff = 'diff --git a/x b/x\n+hello'
        sess = _FakeSession(get=_FakeResp(200, text=diff))
        client = GitHubClient('tok', session=sess)
        out = client.get_pr_diff('owner/repo', 42)
        self.assertEqual(out, diff)
        call = sess.get_calls[0]
        self.assertIn('/repos/owner/repo/pulls/42', call['url'])
        self.assertEqual(call['headers']['Accept'], DIFF_ACCEPT)
        self.assertEqual(call['headers']['Authorization'], 'Bearer tok')

    def test_get_pr_diff_raises_on_error(self):
        sess = _FakeSession(get=_FakeResp(404, text='not found'))
        client = GitHubClient('tok', session=sess)
        with self.assertRaises(GitHubError):
            client.get_pr_diff('owner/repo', 99)

    def test_post_pr_comment_posts_body_and_returns_json(self):
        sess = _FakeSession(post=_FakeResp(201, json_data={'id': 7, 'body': 'hi'}))
        client = GitHubClient('tok', session=sess)
        result = client.post_pr_comment('owner/repo', 42, 'hi')
        self.assertEqual(result['id'], 7)
        call = sess.post_calls[0]
        self.assertIn('/repos/owner/repo/issues/42/comments', call['url'])
        self.assertEqual(call['json'], {'body': 'hi'})

    def test_post_pr_comment_raises_on_error(self):
        sess = _FakeSession(post=_FakeResp(422, text='unprocessable'))
        client = GitHubClient('tok', session=sess)
        with self.assertRaises(GitHubError):
            client.post_pr_comment('owner/repo', 42, 'hi')

    def test_create_review_posts_verdict_body_and_inline_comments(self):
        sess = _FakeSession(post=_FakeResp(200, json_data={'id': 9, 'state': 'CHANGES_REQUESTED'}))
        client = GitHubClient('tok', session=sess)
        comments = [{'path': 'views/lists.py', 'line': 88, 'side': 'RIGHT', 'body': 'IDOR'}]
        out = client.create_review(
            'owner/repo', 42, event='REQUEST_CHANGES', body='summary', comments=comments
        )
        self.assertEqual(out['id'], 9)
        call = sess.post_calls[0]
        self.assertIn('/repos/owner/repo/pulls/42/reviews', call['url'])
        self.assertEqual(call['json']['event'], 'REQUEST_CHANGES')
        self.assertEqual(call['json']['body'], 'summary')
        self.assertEqual(call['json']['comments'], comments)

    def test_create_review_rejects_bad_event(self):
        client = GitHubClient('tok', session=_FakeSession())
        with self.assertRaises(GitHubError):
            client.create_review('owner/repo', 42, event='LGTM')

    def test_create_review_omits_empty_body_and_comments(self):
        sess = _FakeSession(post=_FakeResp(200, json_data={'id': 1}))
        client = GitHubClient('tok', session=sess)
        client.create_review('owner/repo', 42, event='APPROVE')
        self.assertEqual(sess.post_calls[0]['json'], {'event': 'APPROVE'})

    def test_create_review_raises_on_error(self):
        sess = _FakeSession(post=_FakeResp(422, text='line not in diff'))
        client = GitHubClient('tok', session=sess)
        with self.assertRaises(GitHubError):
            client.create_review('owner/repo', 42, event='COMMENT', body='x')

    def test_a_missing_PATH_says_so_instead_of_blaming_the_repo(self):
        """The message a MODEL reads, and it ended an investigation once.

        On its first real run against an unfamiliar repo the investigating step guessed
        `src/checkout.py`, was told "GitHub cannot see varic-org/checkout-sim … a private
        repo needs the 'repo' scope", and concluded from that it had no access at all — so
        it stopped looking and reported it could not diagnose anything, while every file it
        wanted was one correct path away under `services/`. The repo was visible the whole
        time; only the path was wrong."""

        class _Seq:
            """404 for the file, then 200 for the visibility probe."""

            def __init__(self):
                self.urls = []

            def get(self, url, headers=None, timeout=None):
                self.urls.append(url)
                if '/contents/' in url:
                    return _FakeResp(404, text='Not Found')
                return _FakeResp(200, json_data={'full_name': 'owner/repo'})

        sess = _Seq()
        client = GitHubClient('tok', session=sess)
        with self.assertRaises(GitHubAccessError) as caught:
            client.get_repo_file('owner/repo', 'src/checkout.py')
        msg = str(caught.exception)
        self.assertIn('is visible', msg)
        self.assertIn('PATH', msg)
        self.assertIn('src/checkout.py', msg)
        self.assertNotIn("'repo' scope", msg)
        # the probe is ONE extra call, and only after a path already failed
        self.assertEqual(len(sess.urls), 2)

    def test_a_repo_it_really_cannot_see_keeps_the_access_message(self):
        """The probe narrows a 404; it must not swallow the real access failure."""

        class _AllGone:
            def get(self, url, headers=None, timeout=None):
                return _FakeResp(404, text='Not Found')

        client = GitHubClient('tok', session=_AllGone())
        with self.assertRaises(GitHubAccessError) as caught:
            client.get_repo_file('owner/repo', 'src/checkout.py')
        self.assertIn("'repo' scope", str(caught.exception))

    def test_a_probe_that_cannot_answer_leaves_the_original_message(self):
        """A failure to tell the two apart must not become the answer."""

        class _Flaky:
            def get(self, url, headers=None, timeout=None):
                if '/contents/' in url:
                    return _FakeResp(404, text='Not Found')
                raise RuntimeError('network went away')

        client = GitHubClient('tok', session=_Flaky())
        with self.assertRaises(GitHubAccessError) as caught:
            client.get_repo_file('owner/repo', 'src/checkout.py')
        self.assertIn("'repo' scope", str(caught.exception))

    def test_get_repo_file_includes_ref(self):
        sess = _FakeSession(get=_FakeResp(200, text='file-contents'))
        client = GitHubClient('tok', session=sess)
        out = client.get_repo_file('owner/repo', 'CODEBASE_RULEBOOK.md', ref='main')
        self.assertEqual(out, 'file-contents')
        self.assertIn('?ref=main', sess.get_calls[0]['url'])


class ConnectorDispatchTests(SimpleTestCase):
    def test_read_source_dispatches_to_diff(self):
        sess = _FakeSession(get=_FakeResp(200, text='THE DIFF'))
        conn = GitHubConnector(GitHubClient('tok', session=sess))
        out = conn.read_source('pr.diff', {'repo': 'o/r', 'number': 1})
        self.assertEqual(out, 'THE DIFF')

    def test_execute_action_dispatches_to_post_comment(self):
        sess = _FakeSession(post=_FakeResp(201, json_data={'id': 1}))
        conn = GitHubConnector(GitHubClient('tok', session=sess))
        out = conn.execute_action('post_comment', {'repo': 'o/r', 'number': 1, 'body': 'b'})
        self.assertEqual(out['id'], 1)

    def test_execute_action_dispatches_to_post_review(self):
        sess = _FakeSession(post=_FakeResp(200, json_data={'id': 5}))
        conn = GitHubConnector(GitHubClient('tok', session=sess))
        out = conn.execute_action(
            'post_review',
            {
                'repo': 'o/r',
                'number': 1,
                'event': 'COMMENT',
                'body': 'b',
                'comments': [{'path': 'a.py', 'line': 3, 'side': 'RIGHT', 'body': 'x'}],
            },
        )
        self.assertEqual(out['id'], 5)
        self.assertIn('/pulls/1/reviews', sess.post_calls[0]['url'])

    def test_unknown_capability_raises(self):
        conn = GitHubConnector(GitHubClient('tok', session=_FakeSession()))
        with self.assertRaises(GitHubError):
            conn.read_source('nope', {})
        with self.assertRaises(GitHubError):
            conn.execute_action('nope', {})


class FixManifestTests(SimpleTestCase):
    def test_fix_capabilities_registered(self):
        gh = REGISTRY.get('github')
        self.assertIsNotNone(gh.source('pr.comments'))
        self.assertEqual(gh.action('land_fix').blast_radius, BlastRadius.DESTRUCTIVE)
        self.assertEqual(gh.action('reply_comment').blast_radius, BlastRadius.REVERSIBLE)


class FixClientTests(SimpleTestCase):
    def test_get_pr_meta_returns_json_and_hits_pull_url(self):
        sess = _FakeSession(get=_FakeResp(200, json_data={'state': 'open', 'merged': False}))
        client = GitHubClient('tok', session=sess)
        out = client.get_pr_meta('o/r', 8)
        self.assertEqual(out, {'state': 'open', 'merged': False})
        self.assertIn('/repos/o/r/pulls/8', sess.get_calls[0]['url'])
        self.assertEqual(sess.get_calls[0]['headers']['Accept'], 'application/vnd.github+json')

    def test_get_pr_meta_raises_on_error(self):
        client = GitHubClient('tok', session=_FakeSession(get=_FakeResp(404)))
        with self.assertRaises(GitHubError):
            client.get_pr_meta('o/r', 8)

    def test_list_review_comments_trims_fields(self):
        sess = _FakeSession(
            get=_FakeResp(
                200,
                json_data=[
                    {
                        'id': 1,
                        'user': {'login': 'rev'},
                        'path': 'a.py',
                        'line': None,
                        'original_line': 3,
                        'body': 'fix',
                        'html_url': 'u',
                        'diff_hunk': 'noise',
                        'in_reply_to_id': 7,
                    }
                ],
            )
        )
        client = GitHubClient('tok', session=sess)
        (out,) = client.list_review_comments('o/r', 8)
        self.assertEqual(
            out,
            {
                'id': 1,
                'user': 'rev',
                'path': 'a.py',
                'line': 3,
                'body': 'fix',
                'html_url': 'u',
                'in_reply_to_id': 7,
            },
        )
        url = sess.get_calls[0]['url']
        self.assertIn('/pulls/8/comments', url)
        self.assertIn('per_page=100', url)

    def test_list_review_comments_raises_on_error(self):
        client = GitHubClient('tok', session=_FakeSession(get=_FakeResp(500)))
        with self.assertRaises(GitHubError):
            client.list_review_comments('o/r', 8)

    def test_compare_hits_base_dots_head(self):
        sess = _FakeSession(get=_FakeResp(200, json_data={'files': []}))
        client = GitHubClient('tok', session=sess)
        out = client.compare('o/r', 'main', 'staging')
        self.assertEqual(out, {'files': []})
        self.assertIn('/repos/o/r/compare/main...staging', sess.get_calls[0]['url'])

    def test_compare_raises_on_error(self):
        client = GitHubClient('tok', session=_FakeSession(get=_FakeResp(404)))
        with self.assertRaises(GitHubError):
            client.compare('o/r', 'a', 'b')

    def test_merge_branches_posts_and_returns_json(self):
        sess = _FakeSession(post=_FakeResp(201, json_data={'sha': 'abc'}))
        client = GitHubClient('tok', session=sess)
        out = client.merge_branches('o/r', 'feature-x', 'codeagent/wf-1-1', message='land')
        self.assertEqual(out['sha'], 'abc')
        self.assertEqual(
            sess.post_calls[0]['json'],
            {'base': 'feature-x', 'head': 'codeagent/wf-1-1', 'commit_message': 'land'},
        )
        self.assertIn('/repos/o/r/merges', sess.post_calls[0]['url'])

    def test_merge_branches_204_nothing_to_merge(self):
        client = GitHubClient('tok', session=_FakeSession(post=_FakeResp(204)))
        self.assertEqual(client.merge_branches('o/r', 'main', 'x'), {'sha': None, 'merged': False})

    def test_merge_branches_conflict_raises_distinctly(self):
        client = GitHubClient('tok', session=_FakeSession(post=_FakeResp(409, text='conflict')))
        with self.assertRaises(GitHubMergeConflict):
            client.merge_branches('o/r', 'main', 'x')
        self.assertTrue(issubclass(GitHubMergeConflict, GitHubError))

    def test_merge_branches_other_error_is_plain_github_error(self):
        client = GitHubClient('tok', session=_FakeSession(post=_FakeResp(404, text='no branch')))
        with self.assertRaises(GitHubError) as cm:
            client.merge_branches('o/r', 'main', 'x')
        self.assertNotIsInstance(cm.exception, GitHubMergeConflict)

    def test_reply_to_review_comment_posts_body(self):
        sess = _FakeSession(post=_FakeResp(201, json_data={'id': 2}))
        client = GitHubClient('tok', session=sess)
        out = client.reply_to_review_comment('o/r', 8, 101, 'done')
        self.assertEqual(out['id'], 2)
        self.assertIn('/pulls/8/comments/101/replies', sess.post_calls[0]['url'])
        # The mark a later run knows its own reply by (`exec_read._awaiting_reply`).
        self.assertEqual(sess.post_calls[0]['json'], {'body': f'done\n\n{REPLY_MARK}'})

    def test_reply_raises_on_error(self):
        client = GitHubClient('tok', session=_FakeSession(post=_FakeResp(404)))
        with self.assertRaises(GitHubError):
            client.reply_to_review_comment('o/r', 8, 101, 'x')


class FixConnectorDispatchTests(SimpleTestCase):
    def test_read_source_dispatches_pr_comments(self):
        conn = GitHubConnector(
            GitHubClient('tok', session=_FakeSession(get=_FakeResp(200, json_data=[])))
        )
        self.assertEqual(conn.read_source('pr.comments', {'repo': 'o/r', 'number': 8}), [])

    def test_execute_action_dispatches_land_fix(self):
        sess = _FakeSession(post=_FakeResp(201, json_data={'sha': 'abc'}))
        conn = GitHubConnector(GitHubClient('tok', session=sess))
        out = conn.execute_action(
            'land_fix', {'repo': 'o/r', 'base': 'feature-x', 'head': 'staging', 'message': 'm'}
        )
        self.assertEqual(out['sha'], 'abc')
        self.assertIn('/merges', sess.post_calls[0]['url'])

    def test_execute_action_dispatches_reply_comment(self):
        sess = _FakeSession(post=_FakeResp(201, json_data={'id': 3}))
        conn = GitHubConnector(GitHubClient('tok', session=sess))
        out = conn.execute_action(
            'reply_comment', {'repo': 'o/r', 'number': 8, 'comment_id': 101, 'body': 'b'}
        )
        self.assertEqual(out['id'], 3)
        self.assertIn('/comments/101/replies', sess.post_calls[0]['url'])
