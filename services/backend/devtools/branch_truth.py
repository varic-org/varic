"""Which branch a project's work runs on: the repository's own default, never a guess.

`Project.default_branch` defaults to 'main' and was never read from GitHub, so a repository
whose default is `master` (or `develop`, `trunk`) was set up on a stale `main`. `branch_from`
says where the value came from; '' means never learned and the column is a placeholder.

A leaf: imports `repo_branches` and the model, nothing else of the package.
"""

from __future__ import annotations

from django.utils import timezone

from . import repo_branches
from .models import Project

GITHUB, FOLDER, USER = 'github', 'folder', 'user'


def known(project) -> str:
    """The stored branch when it was learned or chosen, else '' (not 'main')."""
    return project.default_branch if project.branch_from else ''


def of(project) -> str:
    """The branch a project's work runs on: learned or chosen, else GitHub's default learned
    now (one call, then stored); '' when nobody can say -- the box or runner then takes the
    remote's own HEAD. Never the column's 'main' placeholder."""
    return known(project) or learn(project)


def learn(project) -> str:
    """GitHub's default branch stored on the project, or '' when GitHub cannot say. A
    person's pick is never overwritten."""
    if project.branch_from in (USER, FOLDER) or not project.github_repo:
        return known(project)
    name = repo_branches.default_of(project)
    if not name:
        return known(project)
    fields = {'default_branch': name, 'branch_from': GITHUB}
    if project.branch_from == GITHUB and name != project.default_branch:
        # GitHub's default moved since it was confirmed: confirm again.
        fields['branch_confirmed_at'] = None
    Project.objects.filter(pk=project.pk).update(**fields)
    for k, v in fields.items():
        setattr(project, k, v)
    return name


def choose(project, name: str, *, source: str = USER) -> None:
    """A person's pick (or their yes to a learned one): stored and confirmed now."""
    fields = {
        'default_branch': name[:200],
        'branch_from': source,
        'branch_confirmed_at': timezone.now(),
    }
    Project.objects.filter(pk=project.pk).update(**fields)
    for k, v in fields.items():
        setattr(project, k, v)


def rearm(project) -> None:
    """The repository changed: what was learned or confirmed is about the old one."""
    fields = {'branch_from': '', 'branch_confirmed_at': None}
    Project.objects.filter(pk=project.pk).update(**fields)
    for k, v in fields.items():
        setattr(project, k, v)
