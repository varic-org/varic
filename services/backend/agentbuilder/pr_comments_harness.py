"""Shared fixtures for tests that read a pull request's review comments and classify
them. A leaf: it imports nothing from the tests that use it, and it is not a `test_*`
module, so Django's discovery never collects it.

Hermetic: every GitHub call is patched at the GitHubClient method level; the classifier
is patched at _llm_classify_items (per item) or _llm_classify (single)."""

import json
from contextlib import contextmanager
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase

from .fixtures import project_for
from .integrations.github import GitHubClient
from .models import Connection

_META = {
    'state': 'open',
    'merged': False,
    'html_url': 'https://github.com/o/r/pull/8',
    'head': {'ref': 'feature-x', 'repo': {'full_name': 'o/r'}},
    'base': {'ref': 'main', 'repo': {'full_name': 'o/r'}},
}
_COMMENTS = [
    {'id': 101, 'user': 'rev', 'path': 'a.py', 'line': 3, 'body': 'null check', 'html_url': 'c1'},
    {'id': 102, 'user': 'rev', 'path': 'b.py', 'line': 9, 'body': 'rename this', 'html_url': 'c2'},
]
_DIFF = 'diff --git a/a.py b/a.py\n+x\n'

# Classifier replies, items indexed in fetch order.
_OPTIONS = ['invalid', 'critical', 'major', 'minor']
_CLASSIFY_RAW = json.dumps(
    {
        'items': [
            {'index': 0, 'label': 'critical', 'reason': 'Null deref is real.'},
            {'index': 1, 'label': 'invalid', 'reason': 'Renaming is out of scope here.'},
        ]
    }
)
_CLASSIFY_ALL_VALID = json.dumps(
    {
        'items': [
            {'index': 0, 'label': 'critical', 'reason': 'Null deref is real.'},
            {'index': 1, 'label': 'minor', 'reason': 'Cheap rename.'},
        ]
    }
)
_CLASSIFY_ALL_INVALID = json.dumps(
    {
        'items': [
            {'index': 0, 'label': 'invalid', 'reason': 'Already null-safe.'},
            {'index': 1, 'label': 'invalid', 'reason': 'Renaming is out of scope here.'},
        ]
    }
)


@contextmanager
def _gh(meta=None, comments=None):
    """Patch the GitHubClient reads the fetch node performs."""
    with (
        patch.object(GitHubClient, 'get_pr_meta', return_value=_META if meta is None else meta),
        patch.object(
            GitHubClient,
            'list_review_comments',
            return_value=_COMMENTS if comments is None else comments,
        ),
        patch.object(GitHubClient, 'get_pr_diff', return_value=_DIFF),
    ):
        yield


class _Base(TestCase):
    def setUp(self):
        User = get_user_model()
        self.user = User.objects.create_user(username='dev', password='pw')
        self.project = project_for(self.user, name='varic', github_repo='o/r')
        Connection.objects.create(
            workspace=self.project.workspace,
            owner=self.user,
            integration='github',
            name='g',
            secret_config={'token': 'ghp_x'},
        )
