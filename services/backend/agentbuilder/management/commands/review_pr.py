"""CLI trigger for the PR-review agent — dogfood it end to end on a real PR.

    python manage.py review_pr <project_id> <owner/repo> <pr_number> \
        [--profile normal|security|performance] \
        [--post] [--verdict comment|approve|changes]

Default (dry run): runs the review graph up to the human gate and prints the
findings that WOULD post — nothing touches GitHub.

With --post: approves those findings and posts ONE real GitHub review (a summary
+ inline line comments + a verdict) as the token's owner (so it shows under that
username). --verdict overrides the auto-pick (critical → request changes, else
comment). The review runs on the project's own selected AI and its own credential
(`review_claude.reviewer_for`); the GitHub token falls back to GITHUB_TOKEN.
"""

import os

from django.core.management.base import BaseCommand, CommandError

from agentbuilder.graphs import approve_pr_review, run_pr_review
from agentbuilder.integrations.github import GitHubClient
from agentbuilder.models import WorkflowRun
from agentbuilder.review_claude import reviewer_for
from llm_core.providers.vendor_complete import VendorRefused


class Command(BaseCommand):
    help = 'Run the PR-review agent on a pull request (dry run, or --post a real review).'

    def add_arguments(self, parser):
        parser.add_argument('project_id', type=int)
        parser.add_argument('repo', help="owner/name, e.g. 'varic-org/project-varic'")
        parser.add_argument('pr_number', type=int)
        parser.add_argument(
            '--profile', default='normal', choices=['normal', 'security', 'performance']
        )
        parser.add_argument(
            '--post',
            action='store_true',
            help='Approve the findings and post a real GitHub review (default: dry run).',
        )
        parser.add_argument(
            '--verdict',
            default=None,
            choices=['comment', 'approve', 'changes'],
            help='Override the review verdict (default: auto).',
        )
        parser.add_argument('--github-token', default=os.environ.get('GITHUB_TOKEN', ''))
        parser.add_argument('--model', default='', help="A model id (default: the project's).")

    def handle(self, *args, **opts):
        from devtools.models import Project

        if not opts['github_token']:
            raise CommandError('no GitHub token (pass --github-token or set GITHUB_TOKEN)')
        try:
            project = Project.objects.get(id=opts['project_id'])
        except Project.DoesNotExist:
            raise CommandError(f'project {opts["project_id"]} not found')

        github = GitHubClient(opts['github_token'])
        try:
            reviewer = reviewer_for(project, opts['model'])
        except VendorRefused as exc:
            raise CommandError(str(exc)) from None

        run = run_pr_review(
            owner=project.owner,
            project=project,
            repo=opts['repo'],
            pr_number=opts['pr_number'],
            profile=opts['profile'],
            github_client=github,
            reviewer=reviewer,
        )

        summary = (self._node(run, 'review') or {}).get('summary', '')
        proposals = (self._node(run, 'gate') or {}).get('proposals', [])
        self.stdout.write(self.style.SUCCESS(f'WorkflowRun {run.id} [{run.status}]'))
        if summary:
            self.stdout.write(f'Diagnosis: {summary}')

        if not proposals:
            self.stdout.write('No findings — nothing to post.')
            return

        self.stdout.write(f'\n{len(proposals)} finding(s):')
        for p in proposals:
            self.stdout.write(f'  • [{p.get("blast_radius", "?")}] {p.get("summary", "")}')

        if not opts['post']:
            self.stdout.write(
                self.style.WARNING('\nDry run — pass --post to post this as one GitHub review.')
            )
            return

        run = approve_pr_review(
            run=run,
            approved_indices=list(range(len(proposals))),
            verdict=opts['verdict'],
            github_client=github,
            reviewer=reviewer,
        )
        review = (self._node(run, 'gate') or {}).get('review') or {}
        if run.status == WorkflowRun.Status.DONE and review:
            self.stdout.write(
                self.style.SUCCESS(
                    f'\nPosted review [{review.get("state", "?")}] '
                    f'{review.get("html_url", "")}'.rstrip()
                )
            )
        else:
            self.stdout.write(self.style.WARNING(f'\nRun ended [{run.status}] — no review posted.'))

    @staticmethod
    def _node(run, node_id):
        nr = run.node_runs.filter(node_id=node_id).first()
        return nr.outputs if nr else None
