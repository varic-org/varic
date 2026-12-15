"""A workstream's branch, minted and stored as one step.

The mint asks "is this name taken?" and then stores it; two creators asking at once (a person
and a workflow, two workers) would both hear "no". So every mint site runs ask-and-store under
one advisory lock per REPOSITORY (`xact_lock`; SQLite's BEGIN IMMEDIATE is the lock there), and
`devtools_runsession_unique_minted_branch` refuses what slips past: the mint is asked again.

Taken means taken in the repository, not the project: projects that share a GitHub repo push
to the same refs. Compared case-insensitively — a branch that differs only in case is the same
ref on a case-insensitive disk.
"""

from __future__ import annotations

import zlib

from django.db import IntegrityError, transaction

from core.dblock import xact_lock

BRANCH_LOCK_KEY = 8_000_001
TRIES = 3


def _repo(project) -> str:
    return (getattr(project, 'github_repo', '') or '').strip().lower()


def lock_key(project) -> int:
    repo = _repo(project)
    return zlib.crc32(repo.encode()) & 0x7FFFFFFF if repo else -int(project.id)


def projects(project):
    """The projects whose branches share `project`'s refs."""
    from .models import Project

    repo = _repo(project)
    return Project.objects.filter(github_repo__iexact=repo) if repo else [project]


def taken(project, branch: str) -> bool:
    """Would storing `branch` put two workstreams on one ref of this repository?"""
    return _taken(projects(project), branch)


def taken_in_repo(repo: str, branch: str) -> bool:
    """`taken` for work with no project (an agent's own repo)."""
    from .models import Project

    return _taken(Project.objects.filter(github_repo__iexact=repo.strip()), branch)


def _taken(where, branch: str) -> bool:
    from .models import RetiredBranch, RunSession

    return (
        RunSession.objects.filter(project__in=where, base_branch__iexact=branch).exists()
        or RetiredBranch.objects.filter(project__in=where, name__iexact=branch).exists()
    )


def store(session, mint, fields=()) -> str:
    """`session.base_branch = mint()`, saved under the repository's lock; minted again when a
    concurrent creator won the name anyway."""
    for attempt in range(TRIES):
        try:
            with transaction.atomic():
                xact_lock(BRANCH_LOCK_KEY, lock_key(session.project))
                session.base_branch = mint()
                session.save(update_fields=['base_branch', *fields])
            return session.base_branch
        except IntegrityError:
            if attempt == TRIES - 1:
                raise
    return session.base_branch
