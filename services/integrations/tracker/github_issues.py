"""GitHub Issues, over REST with the workspace's GitHub connection (no new sign-in).

A GitHub issue has a number, not a key, so Varic names it `GH-<number>` — the shape every
other key has, and what lands in the branch and the pull request title. Docs:
https://docs.github.com/en/rest/issues/issues and /issues/comments. No search, no state
change (`PATCH … state` is never sent).

An issue that already has sub-issues (`sub_issues_summary.total`) is the parent kind. A child
is created in the parent's repository and attached with "Add sub-issue"
(https://docs.github.com/en/rest/issues/sub-issues, read 2026-12-15):
`POST /repos/{owner}/{repo}/issues/{issue_number}/sub_issues` with `sub_issue_id` — the new
issue's `id`, not its number.
"""

import re

from .base import Issue, Tracker, TrackerError, with_footer
from .github_link import TIMEOUT, GithubLink

PREFIX = 'GH'


def _number(key: str) -> str:
    m = re.fullmatch(rf'{PREFIX}-(\d+)', (key or '').strip(), re.I)
    if not m:
        raise TrackerError(f'A GitHub Issues key looks like {PREFIX}-42.')
    return m.group(1)


def _issue(data) -> Issue:
    subs = (data.get('sub_issues_summary') or {}).get('total') or 0
    return Issue(key=f'{PREFIX}-{data["number"]}', title=data.get('title') or '',
                 url=data.get('html_url') or '', takes_children=subs > 0)  # fmt: skip


def get(link, key):
    return _issue(link.rest('GET', f'/repos/{link.repo}/issues/{_number(key)}'))


def create(link, scope, kind, title, body):
    return _issue(link.rest('POST', f'/repos/{scope}/issues',
                            {'title': title, 'body': with_footer(body)}))  # fmt: skip


def create_child(link, parent, title, body):
    made = link.rest('POST', f'/repos/{link.repo}/issues',
                     {'title': title, 'body': with_footer(body)})  # fmt: skip
    link.rest('POST', f'/repos/{link.repo}/issues/{_number(parent.key)}/sub_issues',
              {'sub_issue_id': made['id']})  # fmt: skip
    return _issue(made)


def comment(link, key, body):
    link.rest('POST', f'/repos/{link.repo}/issues/{_number(key)}/comments', {'body': body})


TRACKER = Tracker(
    id='github_issues',
    name='GitHub Issues',
    noun='GitHub issue',
    needs='github',
    preset='',
    scope_label='Repository',
    scope_help='owner/name — empty means each project’s own repository.',
    link=lambda creds, scope, timeout=TIMEOUT: GithubLink(creds['token'], scope, timeout=timeout),
    get=get,
    create=create,
    create_child=create_child,
    comment=comment,
)
