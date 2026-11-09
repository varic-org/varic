"""Shared fixtures for the runner-side ReasoningBank suite (`test_lessons_*.py`).

A LEAF: it imports nothing from its own family, so no sibling can form a cycle, and it is
not a `test_*` module so discovery does not collect it. Carries no TestCase — a fixture
class that did would be collected in every module that binds its name.

Lived at the top of the 667-line `test_lessons.py` before the split.
"""

from unittest import mock

BASE = 'https://example.test'
HEADERS = {'Authorization': 'Bearer x'}


def _proc(stdout='', returncode=0):
    return mock.MagicMock(stdout=stdout, returncode=returncode)


def _review_kwargs(lessons):
    """Common kwargs for the two review builders. We mock the inner git-diff subprocess
    so the builder reaches the prompt-construction path with a non-empty diff."""
    return dict(
        ticket={'id': 'T1', 'raw_markdown': 'do the thing', 'acceptance_criteria': ['ac1']},
        cwd='/tmp/x',
        diff_base='HEAD~1',
        model='claude-sonnet-4-6',
        base_url=BASE,
        token='t',
        lessons=lessons,
    )
