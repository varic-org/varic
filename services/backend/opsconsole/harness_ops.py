"""Shared fixtures for the opsconsole suites — projects and paths.

A LEAF: it imports nothing from its own family, so no sibling can form a cycle,
and its name does not match Django's `test*.py` discovery pattern, so the loader
never collects it as a suite of its own.
"""

from devtools.models import Project

ALL_OPS_PATHS = [
    '/ops/runs',
    '/ops/boxes',
    '/ops/host-work',
]


def make_project(owner, name='Proj', repo='acme/repo'):
    return Project.objects.create(owner=owner, name=name, github_repo=repo)
