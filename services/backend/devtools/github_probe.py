"""A GitHub token held for a whole workspace, checked against that workspace's repos.

A fine-grained token reports no scopes, so its access is proven on a repo: the workspace's
projects' repos (the first `PROBED_REPOS`, asked concurrently), any one granting push. The
row's own Default repo is asked first, so a workspace with no project yet still proves its token.
With no repo anywhere, only "which repo?" is not a rejection -- the answer reads `unreached`, so
the token is kept as not checked; a token GitHub refuses is still a refusal.
"""

from concurrent.futures import ThreadPoolExecutor

from credentials_core import validate
from credentials_core.validate import _github_repo_access

from .models import Project

#: How many of a workspace's repos a GitHub check asks about, at once.
PROBED_REPOS = 5


def probe(workspace_id, kind, secret, default_repo=''):
    live = Project.objects.filter(workspace_id=workspace_id, deleted_at__isnull=True)
    found = live.exclude(github_repo='').order_by('id').values_list('github_repo', flat=True)
    repos = [r for r in dict.fromkeys([default_repo.strip(), *found]) if r][:PROBED_REPOS]
    if not repos:
        verdict = validate(kind, secret)
        nothing_asked = verdict == _github_repo_access(secret, '', ())
        return verdict._replace(unreached=True) if nothing_asked else verdict
    with ThreadPoolExecutor(len(repos)) as pool:
        verdicts = list(pool.map(lambda r: validate(kind, secret, github_repo=r), repos))
    return next((v for v in verdicts if v.ok), None) or next(
        (v for v in verdicts if not v.unreached), verdicts[0]
    )
