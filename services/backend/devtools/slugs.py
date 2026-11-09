import re

SLUG_RE = re.compile(r'^[a-z0-9-]+$')


def repo_path(github_repo: str) -> str:
    """Normalize 'owner/name', an https URL, or a git@ URL → 'owner/name'.

    The form every GitHub REST call wants. This lived inline in three places
    (api.py x2, repo_sync.py) before the stream-changes endpoints would have made
    it four.

    >>> repo_path('owner/name')
    'owner/name'
    >>> repo_path('https://github.com/Foo/Bar.git')
    'Foo/Bar'
    >>> repo_path('git@github.com:a/b.git')
    'a/b'
    """
    s = (github_repo or '').strip().removesuffix('.git')
    if 'github.com' in s:
        s = s.split('github.com', 1)[1].lstrip('/:')
    return s.strip('/')


def repo_slug(github_repo: str) -> str:
    """Sanitize 'owner/name' or a GitHub URL into a systemd-%i-safe slug matching ^[a-z0-9-]+$.

    Accepts 'owner/name', 'https://github.com/owner/name(.git)', or
    'git@github.com:owner/name(.git)'. Lowercases, collapses every run of
    non-[a-z0-9] characters to a single '-', and strips leading/trailing '-'.
    Returns 'project' if the result is empty.

    >>> repo_slug('Owner/My.Repo')
    'owner-my-repo'
    >>> repo_slug('https://github.com/Foo/Bar.git')
    'foo-bar'
    >>> repo_slug('git@github.com:a_b/c.d')
    'a-b-c-d'
    >>> repo_slug('///')
    'project'
    """
    s = (github_repo or '').strip()
    s = re.sub(r'^https?://github\.com/', '', s)
    s = re.sub(r'^git@github\.com:', '', s)
    s = re.sub(r'\.git$', '', s)
    s = s.lower()
    s = re.sub(r'[^a-z0-9]+', '-', s)
    s = s.strip('-')
    return s or 'project'
