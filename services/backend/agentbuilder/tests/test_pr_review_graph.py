"""Conformance: PR-review as a real graph (Level 2 — T2.1/T2.3).

Drives the GENERIC executor via the pr_review graph. Same fakes, same assertions about behavior — proving the
platform subsumes the hardcoded pipeline: diff → review → proposals → gate →
approve posts the comment.
"""

from django.contrib.auth import get_user_model
from django.test import TestCase

from agentbuilder.graphs import approve_pr_review, pr_review_graph, run_pr_review
from agentbuilder.models import NodeRun, WorkflowRun
from agentbuilder.review import Finding, ReviewResult
from agentbuilder.workflow.state import topo_sort
from devtools.models import Project


class _FakeReviewer:
    def __init__(self, result):
        self.result = result
        self.calls = []

    def review(self, diff, instructions):
        self.calls.append({'diff': diff, 'instructions': instructions})
        return self.result


class _FakeGitHubClient:
    def __init__(self, diff='THE DIFF'):
        self._diff = diff
        self.posted = []  # top-level issue comments (legacy path)
        self.reviews = []  # create_review payloads (the PR-review path)

    def get_pr_diff(self, repo, number):
        return self._diff

    def post_pr_comment(self, repo, number, body):
        self.posted.append({'repo': repo, 'number': number, 'body': body})
        return {'id': len(self.posted), 'body': body}

    def create_review(
        self, repo, number, *, event='COMMENT', body='', comments=None, commit_id=None
    ):
        review = {
            'repo': repo,
            'number': number,
            'event': event,
            'body': body,
            'comments': comments or [],
        }
        self.reviews.append(review)
        return {'id': len(self.reviews), 'state': event}


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create(username='dev')
        self.project = Project.objects.create(name='varic', owner=self.user, github_repo='o/r')

    def _run(self, reviewer, gh=None):
        gh = gh or _FakeGitHubClient()
        run = run_pr_review(
            owner=self.user,
            project=self.project,
            repo='o/r',
            pr_number=42,
            profile='security',
            github_client=gh,
            reviewer=reviewer,
        )
        return run, gh


class GraphShapeTests(_Base):
    def test_graph_is_a_valid_dag(self):
        nodes, edges = pr_review_graph()
        order = [n['id'] for n in topo_sort(nodes, edges)]
        self.assertEqual(order, ['start', 'read', 'review', 'propose', 'gate'])

    def test_graph_is_secret_free(self):
        nodes, _ = pr_review_graph()
        blob = repr(nodes)
        for leak in ('token', 'Bearer', 'api_key', 'secret'):
            self.assertNotIn(leak, blob)


class RunPrReviewTests(_Base):
    def test_findings_become_gate_proposals_awaiting_approval(self):
        reviewer = _FakeReviewer(
            ReviewResult(
                summary='2 issues',
                findings=[
                    Finding(body='SQL injection', path='a.py', line=10, severity='critical'),
                    Finding(body='missing authz'),
                ],
            )
        )
        run, gh = self._run(reviewer)
        run.refresh_from_db()

        self.assertEqual(run.status, WorkflowRun.Status.AWAITING_APPROVAL)
        gate = run.node_runs.get(node_id='gate')
        self.assertEqual(gate.status, NodeRun.Status.AWAITING_APPROVAL)
        proposals = gate.outputs['proposals']
        self.assertEqual(len(proposals), 2)
        self.assertEqual(proposals[0]['capability'], 'post_comment')
        self.assertEqual(proposals[0]['blast_radius'], 'reversible')  # v1 invariant
        self.assertIn('a.py:10', proposals[0]['params']['body'])  # path/line folded in
        self.assertEqual(gh.posted, [])  # nothing posted before approval

    def test_diff_flows_through_binding_into_review(self):
        reviewer = _FakeReviewer(ReviewResult(summary='', findings=[]))
        self._run(reviewer)
        # The read node's diff reached the review node via {{ read.value }}…
        self.assertEqual(reviewer.calls[0]['diff'], 'THE DIFF')
        # …and the security profile reached it via {{ trigger.profile }}.
        self.assertIn('SECURITY', reviewer.calls[0]['instructions'])

    def test_no_findings_completes_run_without_pausing(self):
        run, gh = self._run(_FakeReviewer(ReviewResult(summary='clean', findings=[])))
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(gh.posted, [])
        # the gate ran but found nothing to propose
        self.assertEqual(run.node_runs.get(node_id='gate').status, NodeRun.Status.DONE)

    def test_read_failure_fails_the_run(self):
        class Boom(_FakeGitHubClient):
            def get_pr_diff(self, repo, number):
                raise RuntimeError('boom')

        run, _ = self._run(_FakeReviewer(ReviewResult(summary='', findings=[])), gh=Boom())
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.FAILED)
        self.assertEqual(run.node_runs.get(node_id='read').status, NodeRun.Status.FAILED)


class ApprovePrReviewTests(_Base):
    def _paused(self):
        reviewer = _FakeReviewer(
            ReviewResult(summary='2', findings=[Finding(body='one'), Finding(body='two')])
        )
        gh = _FakeGitHubClient()
        run = run_pr_review(
            owner=self.user,
            project=self.project,
            repo='o/r',
            pr_number=42,
            profile='normal',
            github_client=gh,
            reviewer=reviewer,
        )
        return run, gh, reviewer

    def test_approving_all_posts_one_review_with_all_findings(self):
        run, gh, reviewer = self._paused()
        run = approve_pr_review(
            run=run,
            approved_indices=[0, 1],
            github_client=gh,
            reviewer=reviewer,
            user=self.user,
        )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(len(gh.reviews), 1)  # ONE review, not N comments
        self.assertEqual(gh.posted, [])  # legacy per-comment path unused
        body = gh.reviews[0]['body']
        self.assertIn('one', body)
        self.assertIn('two', body)

    def test_approving_subset_reviews_only_approved(self):
        run, gh, reviewer = self._paused()
        run = approve_pr_review(
            run=run,
            approved_indices=[1],
            github_client=gh,
            reviewer=reviewer,
            user=self.user,
        )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.DONE)
        self.assertEqual(len(gh.reviews), 1)
        self.assertIn('two', gh.reviews[0]['body'])
        self.assertNotIn('one', gh.reviews[0]['body'])

    def test_rejecting_all_settles_rejected_and_posts_nothing(self):
        run, gh, reviewer = self._paused()
        run = approve_pr_review(
            run=run,
            approved_indices=[],
            github_client=gh,
            reviewer=reviewer,
            user=self.user,
        )
        run.refresh_from_db()
        self.assertEqual(run.status, WorkflowRun.Status.REJECTED)
        self.assertEqual(gh.reviews, [])
        self.assertEqual(gh.posted, [])

    def test_verdict_override_sets_review_event(self):
        run, gh, reviewer = self._paused()
        approve_pr_review(
            run=run,
            approved_indices=[0, 1],
            verdict='approve',
            github_client=gh,
            reviewer=reviewer,
            user=self.user,
        )
        self.assertEqual(gh.reviews[0]['event'], 'APPROVE')

    def test_resume_does_not_rerun_upstream_nodes(self):
        run, gh, reviewer = self._paused()
        reviewer.calls.clear()  # any further review() call would mean upstream re-ran
        approve_pr_review(
            run=run,
            approved_indices=[0],
            github_client=gh,
            reviewer=reviewer,
            user=self.user,
        )
        self.assertEqual(reviewer.calls, [])  # review node was NOT re-executed on resume
