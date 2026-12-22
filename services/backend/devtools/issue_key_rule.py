"""The workspace's "Require an issue key" rule: validated at save, enforced at claim.

Enforced BEFORE any model runs: a run whose branch, pull request title or commits would
lack the key the repo insists on is refused at push, after the money is spent. So a ticket
whose names would not match stays queued (`claimable`) and says why (`held_reason`).
"""

import re

from . import branch_naming, commit_naming, issue_keys, key_pattern
from .branch_naming import InvalidTemplateError

PLACES = ('branch', 'pr_title', 'commits')
_LABEL = {'branch': 'branch name', 'pr_title': 'PR title', 'commits': 'commit messages'}
PATTERN_MAX_LEN = 120
#: A runner that writes the claim's `commit_prefix` into its commits.
COMMIT_PREFIX_CAP = 'commit-prefix'
_KEY = re.compile(r'\b([A-Z][A-Z0-9_]{0,30})-\d{1,12}\b')
_BAD = 'Use a pattern like [A-Z]+-\\d+ — it’s checked on every name this workspace makes.'


def validate(on: bool, pattern: str, required_in) -> tuple[str, list]:
    p = (pattern or '').strip()
    places = [x for x in PLACES if x in set(required_in or ())]
    if len(set(required_in or ())) != len(places):
        raise InvalidTemplateError(
            'Choose from branch, PR title and commits.', 'issue_key_required_in'
        )
    if not p and not on:
        return '', places
    if len(p) > PATTERN_MAX_LEN:
        raise InvalidTemplateError(
            f'Keep the pattern under {PATTERN_MAX_LEN} characters.', 'issue_key_pattern'
        )
    try:
        re.compile(p)
    except re.error:
        raise InvalidTemplateError(
            'This isn’t a valid pattern. ' + _BAD, 'issue_key_pattern'
        ) from None
    try:
        key_pattern.check(p)
    except key_pattern.Unbounded as exc:
        raise InvalidTemplateError(
            f'This pattern could take too long to check ({exc}). ' + _BAD, 'issue_key_pattern'
        ) from None
    if on and not p:
        raise InvalidTemplateError('Say what a ticket key looks like. ' + _BAD, 'issue_key_pattern')
    if on and not places:
        raise InvalidTemplateError('Choose where the key is required.', 'issue_key_required_in')
    return p, places


def _names(ws, ticket) -> dict:
    """What this ticket's run would be named: its workstream's branch if it has one."""
    from . import api

    session = ticket.stream
    key = issue_keys.key_of(session)
    title = api._ticket_title(ticket)
    branch = (session.base_branch if session else '') or branch_naming.mint_branch(
        title, 'j0', 'runner/job-0', template=ws.branch_template, issue=key
    )
    pr = branch_naming.render_pr_title(
        title, 'j0', ws.pr_title_template or branch_naming.DEFAULT_PR_TITLE_TEMPLATE, issue=key
    )
    head = commit_naming.render_head(ws.commit_template, title, key)
    return {'key': key, 'branch': branch, 'pr_title': pr, 'commits': head}


def held_reason(ws, ticket) -> str:
    if not ws.require_issue_key:
        return ''
    rx = re.compile(ws.issue_key_pattern)
    names = _names(ws, ticket)
    missing = [p for p in ws.issue_key_required_in if not rx.search(names[p] or '')]
    if not missing:
        return ''
    where = ' and '.join(_LABEL[p] for p in missing)
    verb = 'need' if len(missing) > 1 else 'needs'
    if not names['key']:
        fix = 'Link a ticket to its workstream.'
    elif all(_carries(ws, p) for p in missing):
        # Naming already places the key: the branch was named, and worked on, before the issue
        # was linked. A refused delivery can be pushed under a keyed name; else a new one.
        fix = (
            'Its branch was named before the ticket was linked: push it under a name with the key.'
            if _refused(ticket.stream)
            else 'Its branch was named before the ticket was linked and work has run on it: start a '
            'new workstream with this ticket for the work still to do — its branch will carry the key.'
        )
    else:
        fix = 'Change Workspace settings › Branches & PRs so they carry {ticket}.'
    return f'Held before running: the {where} {verb} a ticket key matching {ws.issue_key_pattern}. {fix}'[
        :300
    ]


def chat_names(stream) -> dict:
    """What a chat-built workstream's work is named: its branch, its pull request, the head of
    each step's commit."""
    ws, key = issue_keys.naming(stream.project), issue_keys.key_of(stream)
    title = stream.name or stream.base_branch
    pr = branch_naming.render_pr_title(
        title, f's{stream.id}', ws.pr_title_template or branch_naming.DEFAULT_PR_TITLE_TEMPLATE,
        issue=key, branch=stream.base_branch,
    )  # fmt: skip
    head = commit_naming.render_head(ws.commit_template, title, key)
    return {'key': key, 'branch': stream.base_branch, 'pr_title': pr or title, 'commits': head}


def chat_held(stream) -> str:
    """Why the rule holds a chat-built workstream before any model runs; '' when it does not."""
    ws = issue_keys.naming(stream.project)
    if not ws.require_issue_key:
        return ''
    rx, names = re.compile(ws.issue_key_pattern), chat_names(stream)
    missing = [p for p in ws.issue_key_required_in if not rx.search(names[p] or '')]
    if not missing:
        return ''
    where = ' and '.join(_LABEL[p] for p in missing)
    verb = 'need' if len(missing) > 1 else 'needs'
    if not names['key']:
        fix = 'Link a ticket to this workstream.'
    elif all(_carries(ws, p) for p in missing):
        fix = 'Its branch was named before the ticket was linked: start a new workstream with this ticket.'
    else:
        fix = 'Change Workspace settings › Branches & PRs so they carry {ticket}.'
    return f'This workspace requires a ticket key matching {ws.issue_key_pattern}: the {where} {verb} one. {fix}'[:300]  # fmt: skip


def _refused(stream):
    """A ticket of this workstream whose delivery failed: the one `deliver-as` can push again."""
    from .api.delivery import run_facts

    tickets = list(stream.tickets.all()) if stream is not None else []
    facts = run_facts(tickets)
    return next((t for t in tickets if t.id in facts and facts[t.id].state == 'failed'), None)


def keyed_push(stream, held: str) -> dict | None:
    """`{ticket_id, branch}`: the refused delivery the held strip offers to push under a name
    with the key, that name filled in; None when there is none."""
    from . import api

    key = issue_keys.key_of(stream)
    if not held or not key or stream.user_owned_branch:
        return None
    ws = issue_keys.naming(stream.project)
    if not _carries(ws, 'branch') or issue_keys.in_branch(key, stream.base_branch):
        return None
    ticket = _refused(stream)
    if ticket is None:
        return None
    project = stream.project
    branch = branch_naming.mint_branch(
        stream.name, f's{stream.id}', f'runner/stream-{stream.id}', template=ws.branch_template,
        target=stream.target_branch or project.default_branch, issue=key,
        taken=lambda b: api._branch_taken(project, b),
    )  # fmt: skip
    return {'ticket_id': ticket.id, 'branch': branch}


def _carries(ws, place: str) -> bool:
    """Naming places the key there: the workspace's template, else the built-in one."""
    template = {
        'branch': ws.branch_template or branch_naming.DEFAULT_TEMPLATE,
        'pr_title': ws.pr_title_template or branch_naming.DEFAULT_PR_TITLE_TEMPLATE,
        'commits': ws.commit_template or commit_naming.DEFAULT_TEMPLATE,
    }[place]
    return '{ticket}' in template


def on_link(stream) -> None:
    """After a key is linked or unlinked: the branch named again when it may be
    (`rename_for_key`), and the queued tickets' held reasons said again now, not at the next
    claim."""
    ws = issue_keys.naming(stream.project)
    rename_for_key(stream, ws)
    for t in stream.tickets.filter(status='queued'):
        reason = held_reason(ws, t)
        if t.held_reason != reason:
            t.held_reason = reason
            t.save(update_fields=['held_reason'])


def rename_for_key(stream, ws) -> bool:
    """A key linked after creation, while the rule wants it in the branch and Naming places it:
    a workstream nothing has run on yet is minted its branch again, with the key. One with work
    keeps its branch (its held reason offers to push it under another name)."""
    from . import api, branch_claim

    key = issue_keys.key_of(stream)
    if (
        not (ws.require_issue_key and 'branch' in ws.issue_key_required_in)
        or not key
        or stream.user_owned_branch
        or not _carries(ws, 'branch')
        or issue_keys.in_branch(key, stream.base_branch)
        or stream.runs.exists()
    ):
        return False
    project, old = stream.project, stream.base_branch
    branch_claim.store(
        stream,
        lambda: branch_naming.mint_branch(
            stream.name,
            f's{stream.id}',
            f'runner/stream-{stream.id}',
            template=ws.branch_template,
            target=stream.target_branch or project.default_branch,
            taken=lambda b: b.lower() != old.lower() and api._branch_taken(project, b),
            issue=key,
        ),
    )
    return True


def claimable(project, tickets, caps) -> list:
    """`tickets` minus the ones the rule holds, each one's `held_reason` brought up to date."""
    from . import api

    ws = issue_keys.naming(project)
    if (
        ws.require_issue_key
        and 'commits' in ws.issue_key_required_in
        and COMMIT_PREFIX_CAP not in caps
    ):
        api.logger.warning(
            '[devtools] project %s: withholding work from a runner without the %r capability '
            '— its workspace requires a ticket key in commits. Update the runner.',
            project.id,
            COMMIT_PREFIX_CAP,
        )
        return []
    out = []
    for t in tickets:
        reason = held_reason(ws, t)
        if t.held_reason != reason:
            t.held_reason = reason
            t.save(update_fields=['held_reason'])
        if not reason:
            out.append(t)
    return out


def suggestion(kind: str, server_text: str) -> dict:
    """What a refused push says the repo wants: a key like the one in its example, in the
    place it refused. {} for a refusal that is not about a key."""
    text = server_text or ''
    if kind == 'commit_refused':
        places = ['commits']
    elif kind == 'branch_refused' and _KEY.search(text):
        places = ['branch']
    else:
        return {}
    m = _KEY.search(text)
    return {'pattern': f'{m.group(1)}-\\d+' if m else '[A-Z][A-Z0-9]+-\\d+', 'required_in': places}


def note_refusal(project, kind: str, server_text: str) -> None:
    """Keep the suggestion for Workspace settings › Naming while the rule is off."""
    _suggest(project, suggestion(kind, server_text))


def note_found(project, found) -> None:
    """What setup read in the repository's own files (`setup_core.naming_rules`): a suggestion
    like a refusal's, kept only when it is one this workspace could save."""
    if not isinstance(found, dict) or not found:
        return
    try:
        pattern, places = validate(True, str(found.get('pattern') or ''), found.get('required_in'))
    except (InvalidTemplateError, TypeError):
        return
    _suggest(project, {'pattern': pattern, 'required_in': places})


def _suggest(project, found: dict) -> None:
    ws = project.workspace
    if ws is None or ws.require_issue_key or not found or ws.issue_key_suggestion == found:
        return
    ws.issue_key_suggestion = found
    ws.save(update_fields=['issue_key_suggestion'])
