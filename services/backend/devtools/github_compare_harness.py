"""GitHub's compare API as the cloud Changes pane sees it, with no network: the fixture
every suite that reads a cloud workstream's changes shares (the pane, a chat Review).

`mock_github` patches the lazily-imported `GitHubClient` and the token resolver at their
sources, which is where `api/streams.py::_stream_compare` reads them.

Not a `test_*` module, so Django's discovery never collects it.
"""

from unittest.mock import patch


def _file(
    name,
    status='modified',
    additions=1,
    deletions=1,
    patch_text='@@ -1 +1 @@\n-a\n+b',
    previous_filename=None,
):
    f = {'filename': name, 'status': status, 'additions': additions, 'deletions': deletions}
    if patch_text is not None:
        f['patch'] = patch_text
    if previous_filename:
        f['previous_filename'] = previous_filename
    return f


def _compare(files, head_sha='headsha1'):
    return {
        'commits': [{'sha': 'oldersha'}, {'sha': head_sha}],
        'files': files,
        'merge_base_commit': {'sha': 'mergebase'},
        'base_commit': {'sha': 'basesha'},
    }


def mock_github(test, compare_result):
    """Patch the lazily-imported GitHubClient + token resolution for `test`. Returns the mock
    class so a test can assert on the compare() call args."""
    client = patch('agentbuilder.integrations.github.GitHubClient')
    token = patch('agentbuilder.api_workflow._github_token', return_value='tok')
    cls = client.start()
    token.start()
    test.addCleanup(client.stop)
    test.addCleanup(token.stop)
    if isinstance(compare_result, Exception):
        cls.return_value.compare.side_effect = compare_result
    else:
        cls.return_value.compare.return_value = compare_result
    return cls
