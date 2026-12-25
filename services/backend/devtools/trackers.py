"""The workspace's issue tracker on this plane: which ones are connected, the one in effect
(chosen, or detected from its connections — R849), and the three things Varic does with it — read the issue a person names, create the one they
ask for, and comment the pull request link on it once.

Never a search, never a status change (`integrations.tracker`). Nothing here knows a vendor:
a tracker says what it `needs` (`NEEDS`: an MCP connection made from its preset, or GitHub)
and this module hands it that credential. On a request every tracker call is bounded: a link
opened for one gives each call at most `LOOKUP_SECONDS`, and a lookup is waited on for that
long in a thread of its own (never a shared pool one slow tracker can fill). A lookup that
times out never blocks a workstream (its title is fetched again off the request); a create
does not go on without its issue — it fails, before anything was made, and says so.
"""

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass

from django.db import transaction
from django.db.models import Q

from core import background
from integrations.tracker import Issue, TrackerError, tracker_for, trackers

from . import issue_keys
from .models import IssueLink, PullRequestComment

log = logging.getLogger('varic.trackers')

#: The most a request waits on its tracker, per call and for a lookup as a whole.
LOOKUP_SECONDS = 6.0


def _rows(project, workspace):
    from agentbuilder.agent_sources import _rows

    from .connection_scope import SYSTEM

    return _rows(project, workspace, consult_only=True, actor=SYSTEM)


def _github_token(project, workspace):
    from .credresolve import github_token_for

    return github_token_for(project, workspace=workspace) or ''


def _mcp_credentials(t, project, workspace) -> dict:
    from agentbuilder.mcp_oauth.refresh import fresh
    from credentials_core.sources import resolve_sources

    from .local_box import plane

    rows = _rows(project, workspace)
    rows = [r for r in rows if (r['public_config'] or {}).get('preset') == t.preset]
    sources, missed = resolve_sources(fresh(rows), plane())
    if not sources:
        why = missed[0]['reason'] if missed else 'it is not connected'
        raise TrackerError(f'{t.name} can’t be reached: {why}.')
    return {'source': sources[0]}


@dataclass(frozen=True)
class Need:
    """What a tracker's `needs` means here: whether it is connected, its credential, and the
    scope it takes when the workspace named none."""

    connected: object  # (t, presets, github()) -> bool
    credentials: object  # (t, project, workspace) -> dict
    default_scope: object  # (repo) -> str
    #: The workspace must name a scope (a project key, a team); else the repo is it.
    asks_scope: bool = True
    #: In effect only when the workspace picks it — never detected from its connection.
    implicit: bool = False


NEEDS = {
    'mcp': Need(
        connected=lambda t, presets, github: t.preset in presets,
        credentials=_mcp_credentials,
        default_scope=lambda repo: '',
    ),
    'github': Need(
        connected=lambda t, presets, github: github(),
        credentials=lambda t, project, workspace: {'token': _github_token(project, workspace)},
        default_scope=lambda repo: repo,
        asks_scope=False,
        implicit=True,
    ),
}


def available(workspace, project=None) -> list:
    """The trackers this workspace (and project) has a connection for, in id order."""
    presets = {
        (r['public_config'] or {}).get('preset') for r in _rows(project, workspace) if r['enabled']
    }
    known = {}

    def github():
        if 'github' not in known:
            known['github'] = bool(_github_token(project, workspace))
        return known['github']

    return [t for t in trackers().values() if NEEDS[t.needs].connected(t, presets, github)]


def describe(t) -> dict:
    return {
        'id': t.id,
        'name': t.name,
        'scope_label': t.scope_label,
        'scope_help': t.scope_help,
        'ops': list(t.ops()),
    }


@dataclass(frozen=True)
class Effective:
    """The tracker in effect and where its new tickets go ('' = not known yet). `detected`:
    Varic picked it, not an admin. `ask`: the trackers to ask between when none is."""

    tracker: object = None
    scope: str = ''
    detected: bool = False
    ask: tuple = ()


def implicit(t) -> bool:
    """In effect only by an admin's pick, never detected or filled by a member (GitHub)."""
    return NEEDS[t.needs].implicit


def _latest(ws, ids) -> IssueLink | None:
    """The workspace's most recently linked ticket in one of the trackers `ids`."""
    return (
        IssueLink.objects.filter(session__project__workspace=ws, tracker__in=list(ids))
        .exclude(key='')
        .order_by('-created_at', '-pk')
        .first()
    )


def effective(project, workspace=None, repo: str = '') -> Effective:
    """The stored choice while still connected; else the one connected tracker that is not
    `implicit`; else, with several, the one the workspace's latest linked ticket is in; else
    none, and `ask` names them. Detection reads the workspace's own connections (Settings and
    the dialog name the same one). No network call. With no project (an agent of the
    workspace's own), `workspace` and the `repo` it works on."""
    ws = issue_keys.naming(project) if project is not None else workspace
    repo = (project.github_repo if project is not None else repo) or ''
    t = tracker_for(ws.issue_tracker)
    if t is not None and t in available(ws if project is None else project.workspace, project):
        scope = ws.issue_tracker_scope or NEEDS[t.needs].default_scope(repo)
        return Effective(t, scope, ws.issue_tracker_detected)
    if ws.pk is None:
        return Effective()
    candidates = [c for c in available(ws) if not implicit(c)]
    if len(candidates) > 1:
        last = _latest(ws, [c.id for c in candidates])
        found = [c for c in candidates if last is not None and c.id == last.tracker]
        if not found:
            return Effective(ask=tuple(candidates))
        candidates = found
    if not candidates:
        return Effective()
    t = candidates[0]
    stored = ws.issue_tracker_scope if ws.issue_tracker == t.id else ''
    return Effective(t, stored or NEEDS[t.needs].default_scope(repo), True)


def chosen(project, workspace=None, repo: str = ''):
    """`(tracker, scope)` in effect (`effective`); `(None, '')` when none is."""
    e = effective(project, workspace, repo)
    return e.tracker, e.scope


def _plain(text: str) -> str:
    return re.sub(r'[^a-z0-9]', '', (text or '').lower())


def _alike(a: str, b: str) -> bool:
    """Equal, or one inside the other — two characters at least, so `r` matches nothing."""
    return bool(a and b) and (a == b or (min(len(a), len(b)) > 1 and (a in b or b in a)))


def _pick(t, listed, ws, names) -> str:
    """One project → it; several → the latest linked key's, else the one named like the
    project or repo; else ''."""
    if len(listed) == 1:
        return listed[0].value
    last = _latest(ws, [t.id])
    prefix = last.key.rsplit('-', 1)[0].upper() if last is not None else ''
    hit = [s for s in listed if prefix and s.key.upper() == prefix]
    if not hit:
        names = [_plain(n) for n in names if _plain(n)]
        hit = [
            s for s in listed if any(_alike(_plain(x), n) for x in (s.key, s.name) for n in names)
        ]
    return hit[0].value if len(hit) == 1 else ''


def list_scopes(t, project, workspace=None):
    """Where `t`'s new tickets may go, or None when it cannot list them (no `scopes`, or it
    failed or took longer than `LOOKUP_SECONDS`). Never raises."""
    if not t.scopes:
        return None
    try:
        creds = _credentials(t, project, workspace)
        return _bounded(lambda: _with(t, creds, '', t.scopes, LOOKUP_SECONDS), LOOKUP_SECONDS)
    except TrackerError as exc:
        log.warning('[trackers] listing %s: %s', t.name, exc)
        return None


def find_scope(t, project, workspace=None, repo: str = ''):
    """`(scope, listed)`: where `t`'s new tickets go, found from its listing and stored on the
    workspace (`fill_empty`), or '' — and the listing, for the dialog to ask from."""
    ws = workspace if project is None else project.workspace
    listed = list_scopes(t, project, ws)
    if not listed:
        return '', listed
    repo = (project.github_repo if project is not None else repo) or ''
    names = [project.name if project is not None else '', repo.rsplit('/', 1)[-1]]
    scope = _pick(t, listed, ws, names)
    if scope:
        fill_empty(ws, t, scope)
    return scope, listed


def ensure_scope(t, project, workspace=None, repo: str = '') -> str:
    return find_scope(t, project, workspace, repo)[0]


def fill_empty(ws, t, scope: str) -> bool:
    """Store `t` and `scope` as the workspace's tracker — only where nothing in effect would be
    overwritten: no tracker, one (detected or chosen) no longer connected, or `t` itself with
    no scope (an admin's pick of `t` stays theirs). True when it wrote."""
    from .models import Workspace

    rows = Workspace.objects.filter(pk=ws.pk)
    wrote = rows.filter(issue_tracker=t.id, issue_tracker_scope='').update(
        issue_tracker_scope=scope
    )
    if not wrote:
        empty = Q(issue_tracker='')
        gone = tracker_for(ws.issue_tracker)
        if ws.issue_tracker and (gone is None or gone not in available(ws)):
            empty |= Q(issue_tracker=ws.issue_tracker, issue_tracker_scope=ws.issue_tracker_scope)
        wrote = rows.filter(empty).update(
            issue_tracker=t.id, issue_tracker_scope=scope, issue_tracker_detected=True
        )
    if wrote:
        ws.refresh_from_db(
            fields=['issue_tracker', 'issue_tracker_scope', 'issue_tracker_detected']
        )
    return bool(wrote)


def validate_choice(workspace, tracker_id: str, scope: str) -> tuple[str, str]:
    from agentbuilder.connection_access import not_available

    from .branch_naming import InvalidTemplateError

    if not tracker_id:
        return '', ''
    t = tracker_for(tracker_id)
    if t is None or t not in available(workspace):
        raise InvalidTemplateError(not_available(workspace, t), 'issue_tracker')
    scope = (scope or '').strip()[:200]
    if not scope and NEEDS[t.needs].asks_scope and not t.scopes:
        raise InvalidTemplateError(
            f'Say which {t.scope_label} new tickets go to.', 'issue_tracker_scope'
        )
    return t.id, scope


def _credentials(t, project, workspace=None) -> dict:
    """What `t.link` needs, resolved here, on the request's thread (it reads the database)."""
    return NEEDS[t.needs].credentials(t, project, workspace)


def _with(t, creds, scope, fn, timeout=None):
    """`fn(link)` on a link opened for it; `timeout` bounds each call it makes."""
    with t.link(creds, scope, timeout) if timeout else t.link(creds, scope) as link:
        return fn(link)


def _run(t, project, scope, fn, workspace=None, timeout=None):
    return _with(t, _credentials(t, project, workspace), scope, fn, timeout)


def _bounded(fn, seconds):
    """`fn()`, waited on for `seconds` in a thread of its own: one slow tracker never holds up
    another request's lookup. Left running past the wait, it ends with its link's timeout."""
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='tracker')
    try:
        return pool.submit(fn).result(timeout=seconds)
    except FutureTimeout:
        raise TrackerError('The tracker took too long to answer.') from None
    finally:
        pool.shutdown(wait=False)


def unknown_scope(t) -> str:
    return (
        f'Couldn’t tell which {t.scope_label} new tickets go to — pick it in Workspace '
        'settings › Branches & PRs.'
    )


@dataclass
class Found:
    """What the tracker said about a workstream's issue, before the workstream exists."""

    tracker: str = ''
    issue: Issue | None = None  # the one it implements, when the tracker answered
    parent: Issue | None = None  # the epic a typed key named; `issue` is its new child
    created: bool = False
    notice: str = ''


def resolve(project, key: str, create: bool, title: str) -> Found:
    """Ask the tracker about a workstream's issue — every network call happens here, before
    any row is written. A typed `key` that it does not answer for in time is linked as typed
    (its title fetched later). `create` that fails raises: nothing was created, and the
    workstream must not be either, or it would wait on an issue that never comes."""
    t, scope = chosen(project)
    if t is None or not (t.create if create else key and t.get):
        return Found()
    if create and not scope:
        scope = ensure_scope(t, project)
        if not scope:
            return Found(notice=unknown_scope(t))

    def look(link):
        if create:
            return t.create(link, scope, '', title, f'Workstream “{title}”.'), None
        issue = t.get(link, key)
        if issue.takes_children and t.create_child:
            return t.create_child(link, issue, title, f'Part of {issue.key}.'), issue
        return issue, None

    creds = _credentials(t, project)
    if create:
        try:
            issue, _ = _with(t, creds, scope, look, LOOKUP_SECONDS)
        except TrackerError as exc:
            raise TrackerError(
                f'Couldn’t create the ticket in {t.name}: {exc} Nothing was created; try again, '
                f'or link a ticket you made in {t.name}.'
            ) from None
        return Found(t.id, issue, None, created=True)
    try:
        issue, parent = _bounded(
            lambda: _with(t, creds, scope, look, LOOKUP_SECONDS), LOOKUP_SECONDS
        )
    except TrackerError as exc:
        log.warning('[trackers] %s: %s', key, exc)
        return Found(t.id, notice=f'Couldn’t check {key} in {t.name} just now: {exc}')
    return Found(t.id, issue, parent, created=parent is not None)


def apply(stream, key: str, found: Found, user) -> str:
    """The link rows for what `resolve` found; '' or its notice."""
    if key:
        issue_keys.link(stream, key, user)
    if found.issue is not None:
        record(stream, found.issue, user, found.tracker, created=found.created)
        if found.parent is not None:
            record(
                stream, found.parent, user, found.tracker, created=False, role=IssueLink.Role.PARENT
            )
    elif found.tracker and key:
        IssueLink.objects.filter(session=stream, role=IssueLink.Role.IMPLEMENTS).update(
            tracker=found.tracker
        )
        fetch_title_later(stream)
    return found.notice


def attach(stream, key: str, user) -> str:
    """Link a typed `key` to a workstream that already exists; '' or a notice when its tracker
    did not answer. Never refused for that."""
    return apply(stream, key, resolve(stream.project, key, False, stream.name), user)


def record(
    stream, issue: Issue, user, tracker_id: str, created: bool, role=IssueLink.Role.IMPLEMENTS
):
    """The link row for an issue a tracker answered for — its own URL and title."""
    lookup = {'key': issue.key} if role != IssueLink.Role.IMPLEMENTS else {}
    IssueLink.objects.update_or_create(
        session=stream,
        role=role,
        **lookup,
        defaults={
            'key': issue.key,
            'url': issue.url,
            'title': issue.title[:300],
            'created_by_varic': created,
            'tracker': tracker_id,
            'linked_by': user,
        },
    )


def fetch_title_later(stream) -> None:
    """A typed key whose tracker did not answer in time: its title, off the request."""
    from .tasks.trackers import fetch_issue_title

    row = issue_keys.implementing(stream)
    if row is not None and row.tracker and not row.title:
        transaction.on_commit(lambda: background.submit(fetch_issue_title, row.pk))


def fetch_title(link_id: int) -> None:
    row = IssueLink.objects.select_related('session__project').filter(pk=link_id).first()
    t = tracker_for(row.tracker) if row else None
    if t is None or not t.get or row.title:
        return
    project = row.session.project
    try:
        issue = _run(t, project, chosen(project)[1], lambda link: t.get(link, row.key))
    except TrackerError as exc:
        log.info('[trackers] title of %s: %s', row.key, exc)
        return
    IssueLink.objects.filter(pk=row.pk, title='').update(
        title=issue.title[:300], url=row.url or issue.url
    )


def after_pr(session_id, pr_url: str) -> None:
    """A pull request opened for this workstream: say so on its issue, off the request."""
    from .tasks.trackers import issue_writeback

    if not session_id or not pr_url:
        return
    pending = (
        IssueLink.objects.filter(session_id=session_id, role=IssueLink.Role.IMPLEMENTS)
        .exclude(tracker='')
        .exclude(writeback=pr_url)
    )
    if pending.exists():
        transaction.on_commit(lambda: background.submit(issue_writeback, session_id, pr_url))


def say_pull_request(t, project, scope, key: str, pr_url: str, workspace=None) -> None:
    """The one write Varic makes on an issue it did not create: a comment naming the pull
    request. Never a status change. Raises `TrackerError`."""
    say = f'Pull request: {pr_url}'
    _run(t, project, scope, lambda link: t.comment(link, key, say), workspace)


def write_back(session_id, pr_url: str) -> bool:
    """Comment `pr_url` on the implementing issue, once. True when it was said now. The row is
    claimed before the tracker is called (no transaction held across the network) and given
    back if the tracker refused."""
    row = (
        IssueLink.objects.select_related('session__project')
        .filter(session_id=session_id, role=IssueLink.Role.IMPLEMENTS)
        .first()
    )
    t = tracker_for(row.tracker) if row else None
    if t is None or not t.comment:
        return False
    claimed = IssueLink.objects.filter(pk=row.pk, writeback=row.writeback).exclude(writeback=pr_url)
    if not claimed.update(writeback=pr_url):
        return False
    project = row.session.project
    try:
        say_pull_request(t, project, chosen(project)[1], row.key, pr_url)
    except TrackerError as exc:
        log.warning('[trackers] write-back to %s: %s', row.key, exc)
        IssueLink.objects.filter(pk=row.pk, writeback=pr_url).update(writeback=row.writeback)
        return False
    return True


def write_back_pr(workspace, project, repo: str, key: str, pr_url: str) -> str:
    """An agent's pull request said on `key`, once (`PullRequestComment` is the claim): '' when
    said now or before, else why not."""
    t, scope = chosen(project, workspace, repo)
    if t is None or not t.comment:
        return ''
    claim, made = PullRequestComment.objects.get_or_create(
        workspace=workspace, key=key, pr_url=pr_url[:500], defaults={'tracker': t.id}
    )
    if not made:
        return ''
    try:
        say_pull_request(t, project, scope, key, pr_url, workspace)
    except TrackerError as exc:
        claim.delete()
        return f'Could not comment it on {key}: {exc}'
    return ''
