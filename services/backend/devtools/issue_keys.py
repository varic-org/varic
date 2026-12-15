"""Workspace naming and a workstream's issue key, as every mint and claim site reads them.

Naming is the WORKSPACE's (owner, 2026-12-15): a project inherits its workspace's branch and
pull request title templates and overrides nothing. A workstream may carry ONE implementing
issue key, typed by a person; `{ticket}` renders it, and the pull request body says it
implements it. No key, no trace.
"""

import re

from .branch_naming import InvalidTemplateError
from .models import IssueLink, Workspace

# `UF-1394`, `ENG_2-7`: a tracker key's shape, not one tracker's. Capped so a key can never
# push a branch past its column.
KEY_SHAPE = re.compile(r'[A-Za-z][A-Za-z0-9_]{0,30}-\d{1,12}')
NOT_A_KEY = 'That isn’t a ticket key — it looks like PROJ-123.'


def naming(project) -> Workspace:
    """The project's workspace, whose naming it uses. A project with no workspace (an ops
    fixture) names like a workspace that never set anything."""
    return project.workspace or Workspace()


#: A key as people write one in prose: an upper-case project key, so `utf-8` and `gpt-4` in a
#: sentence are not issues. Read off messages only — never a tracker search.
_KEY_IN_TEXT = re.compile(r'(?<![\w/-])([A-Z][A-Z0-9_]{1,30}-\d{1,12})(?![\w-])')


def keys_in(*texts: str) -> list:
    """The issue keys written in `texts`, first-seen order, each once."""
    return list(dict.fromkeys(k for t in texts for k in _KEY_IN_TEXT.findall(t or '')))


def clean_key(raw: str, field: str = 'issue_key') -> str:
    """The key as its tracker writes it: Jira and Linear keys are upper case."""
    key = (raw or '').strip()
    if not KEY_SHAPE.fullmatch(key):
        raise InvalidTemplateError(NOT_A_KEY, field)
    return key.upper()


def implementing(session):
    if session is None:
        return None
    return session.issue_links.filter(role=IssueLink.Role.IMPLEMENTS).first()


def key_of(session) -> str:
    link = implementing(session)
    return link.key if link else ''


def link(session, raw_key: str, user=None) -> IssueLink:
    """Make `raw_key` the workstream's implementing issue, replacing any it had."""
    key = clean_key(raw_key)
    row, _ = IssueLink.objects.update_or_create(
        session=session,
        role=IssueLink.Role.IMPLEMENTS,
        defaults={
            'key': key,
            'url': '',
            'title': '',
            'linked_by': user,
            'tracker': '',
            'created_by_varic': False,
            'writeback': '',
        },
    )
    return row


def link_url(row, project) -> str:
    """The address the connected tracker gave; '' (plain text) without a tracker."""
    return row.url


def chat_keys(conversation) -> list:
    """The issue keys people wrote in a workstream's chat; [] in General chat, which has no
    issue features. Read off the messages — never a tracker search."""
    if conversation.stream_id is None:
        return []
    texts = conversation.messages.filter(role='user').values_list('content', flat=True)
    return keys_in(*texts)


def draft_issue(conversation, keys: list, text: str) -> dict:
    """What a drafted ticket says about its issue: the chat's key its own text names, else the
    chat's one key. `issue_offer` — the workstream has no implementing issue yet, so the draft
    offers to link it; with one, creating the ticket links the key as `relates`."""
    key = next((k for k in keys if k in text), keys[0] if len(keys) == 1 else '')
    return {
        'issue_key': key,
        'issue_offer': bool(key) and implementing(conversation.stream) is None,
    }


def relate(session, key: str, user=None) -> None:
    """`key`, written in this workstream's chat, beside the issue it implements."""
    row = implementing(session)
    if row is None or row.key == key:
        return
    IssueLink.objects.update_or_create(
        session=session, role=IssueLink.Role.RELATES, key=key,
        defaults={'url': '', 'linked_by': user},
    )  # fmt: skip


def unlink(session) -> None:
    session.issue_links.filter(role=IssueLink.Role.IMPLEMENTS).delete()


def issue_out(session):
    """The workstream's issue for the UI, or None. `in_branch` False = it was linked after
    the branch was named, so the key reaches the pull request title only."""
    row = implementing(session)
    if row is None:
        return None
    return {
        'key': row.key,
        'url': link_url(row, session.project),
        'title': row.title,
        'in_branch': in_branch(row.key, session.base_branch),
        'tracker': row.tracker,
    }


def in_branch(key: str, branch: str) -> bool:
    """`key` written in `branch` as itself: `UF-1` is not in `feat/UF-12-x`."""
    return bool(re.search(rf'(?<![A-Za-z0-9]){re.escape(key)}(?![0-9])', branch or '', re.I))


def batch_session(tickets):
    """The one workstream a claimed batch belongs to, or None for a mixed / General batch."""
    ids = {t.stream_id for t in tickets}
    return tickets[0].stream if len(ids) == 1 and None not in ids else None


def pr_lines(session) -> list:
    """`issue_lines` on the claim: what the runner adds to the pull request body."""
    if session is None:
        return []
    return [
        {'key': r.key, 'url': link_url(r, session.project), 'role': r.role}
        for r in session.issue_links.all()
    ]
