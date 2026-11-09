"""R41 fetch node: trigger -> fetch(pr.comments). What counts as a fixable PR, and
an honest failure for every PR that is not one (closed, merged, forked, comment-less,
un-numbered) — plus the truncation flag that keeps the gate card from claiming
completeness it does not have."""

from ..comment_fix_harness import _COMMENTS, _DIFF, _META, _Base, _gh
from ..integrations.github import ADDRESSED, REPLY_MARK
from ..models import WorkflowDefinition, WorkflowRun
from ..run_builder import run_definition


class FetchNodeTests(_Base):
    """trigger → fetch(pr.comments): honest failures for every un-fixable PR."""

    def _run(self, meta=None, comments=None, payload=None):
        d = WorkflowDefinition.objects.create(
            owner=self.user,
            project=self.project,
            name='wf',
            nodes=[
                {'id': 'start', 'type': 'trigger', 'config': {'cfg': {}}},
                {
                    'id': 'fetch',
                    'type': 'read',
                    'config': {'cfg': {'integration': 'github', 'capability': 'pr.comments'}},
                },
            ],
            edges=[{'source': 'start', 'target': 'fetch'}],
        )
        with _gh(meta=meta, comments=comments):
            return run_definition(
                d,
                owner=self.user,
                project=self.project,
                trigger_payload={'pr_number': 8} if payload is None else payload,
            )

    def test_open_commented_pr_fetches_everything(self):
        run = self._run()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        out = run.node_runs.get(node_id='fetch').outputs
        self.assertEqual(out['head_branch'], 'feature-x')
        self.assertEqual(out['pr_number'], 8)
        self.assertEqual(out['repo'], 'o/r')  # from project.github_repo — no node config needed
        self.assertEqual(out['pr_url'], 'https://github.com/o/r/pull/8')
        self.assertEqual(out['comments'], _COMMENTS)
        self.assertEqual(out['comment_count'], 2)
        self.assertEqual(out['diff'], _DIFF)

    def test_closed_pr_fails_clearly(self):
        run = self._run(meta={**_META, 'state': 'closed'})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('closed', run.error)

    def test_merged_pr_fails_clearly(self):
        run = self._run(meta={**_META, 'merged': True})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('already merged', run.error)

    def test_fork_head_fails_clearly(self):
        run = self._run(meta={**_META, 'head': {'ref': 'x', 'repo': {'full_name': 'fork/r'}}})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('fork', run.error)

    def test_zero_comments_fails_clearly(self):
        run = self._run(comments=[])
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('no inline review comments', run.error)

    def test_missing_pr_number_fails_clearly(self):
        run = self._run(payload={'via': 'test-run'})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('PR number', run.error)

    def test_non_numeric_pr_number_fails_clearly(self):
        """A garbage pr_number ('8; rm -rf') dies at int() — it never reaches a
        GitHub URL, so there is no path/format injection surface."""
        run = self._run(payload={'pr_number': '8; rm -rf'})
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('8; rm -rf', run.error)

    def test_hundred_comments_flags_truncation(self):
        """per_page=100 single page: a full page is flagged so the gate card and
        replies scope stay honest instead of silently claiming completeness."""
        many = [
            {
                'id': i,
                'user': 'rev',
                'path': 'a.py',
                'line': 1,
                'body': f'c{i}',
                'html_url': f'u{i}',
            }
            for i in range(100)
        ]
        run = self._run(comments=many)
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        out = run.node_runs.get(node_id='fetch').outputs
        self.assertEqual(out['comment_count'], 100)
        self.assertTrue(out['comments_truncated'])

    def test_few_comments_not_flagged_truncated(self):
        run = self._run()
        self.assertFalse(run.node_runs.get(node_id='fetch').outputs['comments_truncated'])


def _c(cid, body, reply_to=None):
    # One login throughout, as on the real run: a project acting as its owner's account
    # replies under the name that person reviews with.
    return {
        'id': cid,
        'user': 'dev',
        'path': 'a.py',
        'line': 3,
        'body': body,
        'html_url': f'c{cid}',
        'in_reply_to_id': reply_to,
    }


#: Four threads as GitHub lists them (oldest first; a reply names its thread's first comment).
_THREADS = [
    _c(1, 'null check'),  # answered by an earlier run, before replies carried the mark
    _c(2, 'rename this'),  # answered by us, then the person came back
    _c(3, 'missing test'),  # never answered
    _c(4, f'{ADDRESSED} — https://github.com/o/r/pull/8', reply_to=1),
    _c(5, f'Renaming is out of scope here.\n\n{REPLY_MARK}', reply_to=2),
    _c(6, 'still wrong on line 9', reply_to=2),
]


class OurOwnRepliesTests(_Base):
    """A second run on the same PR reads what the first run posted. The product's own
    reply is not a review comment, and a thread it answered last is not waiting."""

    _run = FetchNodeTests._run

    def test_only_what_a_person_said_after_us_is_fetched(self):
        run = self._run(comments=_THREADS)
        self.assertEqual(run.status, WorkflowRun.Status.DONE, run.error)
        fetch = run.node_runs.get(node_id='fetch')
        self.assertEqual([c['id'] for c in fetch.outputs['comments']], [3, 6])
        self.assertEqual(fetch.outputs['comment_count'], 2)
        # The shape downstream steps and the gate read is the one it always was.
        self.assertEqual(set(fetch.outputs['comments'][0]), set(_COMMENTS[0]))
        (left,) = [e for e in fetch.trace if e.get('kind') == 'already_answered']
        self.assertEqual(left['left_out'], 4)

    def test_a_pr_answered_in_full_fails_with_the_sentence(self):
        run = self._run(comments=[_THREADS[0], _THREADS[3]])
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertIn('already ends with a reply from this workflow', run.error)
