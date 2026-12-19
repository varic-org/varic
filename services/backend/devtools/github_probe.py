"""A GitHub token held for a whole workspace, checked against that workspace's repos.

A fine-grained token reports no scopes, so its access is proven on a repo: the workspace's
projects' repos (the first `PROBED_REPOS`, asked concurrently), any one granting push. The
row's own Default repo is asked first, so a workspace with no project yet still proves its token.
With no repo anywhere, only "which repo?" is not a rejection -- the answer reads `unreached`, so
the token is kept as not checked; a token GitHub refuses is still a refusal. A person's own token
needs no repo (`repo_optional`, `signed_in`): GitHub knowing it is enough.
"""

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as TooSlow

from credentials_core import GITHUB_PAT, Verdict, validate
from credentials_core.validate import _github_repo_access

from .models import Project

#: How many of a workspace's repos a GitHub check asks about, at once.
PROBED_REPOS = 5


def _repo_asked(verdict, secret) -> bool:
    """GitHub knows the token, and only its access to a repo is left to prove."""
    return verdict == _github_repo_access(secret, '', ())


def signed_in(secret):
    """GitHub's answer to who `secret` is, with no repo in it."""
    verdict = validate(GITHUB_PAT, secret)
    return Verdict(True, (), '') if _repo_asked(verdict, secret) else verdict


def _within(seconds, ask):
    """`ask()`, or `unreached` when GitHub has not answered in `seconds`, all its calls together."""
    pool = ThreadPoolExecutor(1)
    try:
        return pool.submit(ask).result(seconds)
    except TooSlow:
        return Verdict(False, (), 'GitHub took too long to answer.', unreached=True)
    finally:
        pool.shutdown(wait=False)


def probe(workspace_id, kind, secret, default_repo='', repo_optional=False, within=None):
    """`within`: the seconds a person waiting for the answer is given, else each call's own limit."""
    live = Project.objects.filter(workspace_id=workspace_id, deleted_at__isnull=True)
    found = live.exclude(github_repo='').order_by('id').values_list('github_repo', flat=True)
    repos = [r for r in dict.fromkeys([default_repo.strip(), *found]) if r][:PROBED_REPOS]
    if within is not None:
        return _within(within, lambda: _verdict(kind, secret, repos, repo_optional))
    return _verdict(kind, secret, repos, repo_optional)


def _verdict(kind, secret, repos, repo_optional):
    if not repos:
        if repo_optional:
            return signed_in(secret)
        verdict = validate(kind, secret)
        return verdict._replace(unreached=True) if _repo_asked(verdict, secret) else verdict
    with ThreadPoolExecutor(len(repos)) as pool:
        verdicts = list(pool.map(lambda r: validate(kind, secret, github_repo=r), repos))
    return next((v for v in verdicts if v.ok), None) or next(
        (v for v in verdicts if not v.unreached), verdicts[0]
    )
