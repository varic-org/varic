"""What workflows and agents do with the workspace's tracker, without a per-run approval: create
an issue for a finding, and — when a finding with the same fingerprint was filed before — comment
the new evidence on the issue Varic made for it. Never a second issue, never a reopen, never a
status change, never a search.

The one ACT-tier capability (`agentbuilder.integrations.tracker`), and the workspace can turn it
off: `Workspace.agents_create_issues` (Settings › Naming › Issue tracker).
"""

from django.db.models import F

from integrations.tracker import Issue, TrackerError

from . import issue_keys, trackers
from .models import IssueFingerprint

OFF = 'Agents may not create tickets in this workspace (Workspace settings › Branches & PRs).'
NO_TRACKER = (
    'No ticket tracker that creates tickets is connected — connect Jira, Linear or GitHub in '
    'Integrations (or pick one in Workspace settings › Branches & PRs when several are '
    'connected).'
)


def refusal(project, workspace=None, repo: str = '') -> str:
    """'' when an agent may create issues for `project` (with none: in `workspace`, for the
    `repo` it works on); else the sentence that says why not."""
    ws = issue_keys.naming(project) if project is not None else workspace
    if not ws.agents_create_issues:
        return OFF
    t, _ = trackers.chosen(project, ws, repo)
    return '' if t is not None and t.create else NO_TRACKER


def file(
    project, title: str, body: str, kind: str = '', parent_key: str = '', fingerprint: str = '',
    workspace=None, repo: str = '',
):  # fmt: skip
    """`{key, url, created}` — the issue this finding lives on. `created` False = a finding
    seen before: its evidence was commented on the issue already filed for it."""
    if project is not None:
        workspace = project.workspace
    if why := refusal(project, workspace, repo):
        raise TrackerError(why)
    t, scope = trackers.chosen(project, workspace, repo)
    if not scope:
        scope = trackers.ensure_scope(t, project, workspace, repo)
    if not scope:
        raise TrackerError(trackers.unknown_scope(t))
    fingerprint = (fingerprint or '').strip()[:200]
    claim = None
    if fingerprint and workspace:
        # The claim comes first: two runs with one finding file ONE issue (`key` '' = filing).
        claim, made = IssueFingerprint.objects.get_or_create(
            workspace=workspace, tracker=t.id, fingerprint=fingerprint
        )
        if not made:
            return _seen_again(t, project, scope, workspace, claim, body)

    def make(link):
        if parent_key and t.create_child and t.get:
            return t.create_child(link, t.get(link, parent_key), title, body)
        return t.create(link, scope, kind, title, body)

    try:
        issue = trackers._run(t, project, scope, make, workspace)
    except BaseException:
        if claim is not None:
            claim.delete()
        raise
    url = issue.url
    if claim is not None:
        IssueFingerprint.objects.filter(pk=claim.pk).update(key=issue.key, url=url)
    return {'key': issue.key, 'url': url, 'created': True}


def _seen_again(t, project, scope, workspace, known, body) -> dict:
    if not known.key:
        raise TrackerError('The ticket for this finding is being created right now.')
    if not t.comment:
        raise TrackerError(
            f'{t.name} takes no comments, so this finding cannot be added to {known.key}.'
        )
    say = f'Seen again:\n\n{body}'
    trackers._run(t, project, scope, lambda link: t.comment(link, known.key, say), workspace)
    IssueFingerprint.objects.filter(pk=known.pk).update(seen=F('seen') + 1)
    return {'key': known.key, 'url': known.url, 'created': False}


def prepare(project, key: str, create: bool, title: str, body: str):
    """`(found, note)` for a run's workstream-to-be, asked of the tracker BEFORE the workstream
    exists (`give` writes it): a `key` looked up, or a new issue filed when agents may. The
    note says why it has none — never a refusal of the run."""
    if key:
        return trackers.resolve(project, key, False, title), ''
    if not create:
        return trackers.Found(), ''
    if why := refusal(project):
        return trackers.Found(), why
    try:
        out = file(project, title, body)
    except TrackerError as exc:
        return trackers.Found(), f'Couldn’t create the ticket: {exc}'
    t, _ = trackers.chosen(project)
    issue = Issue(key=out['key'], title=title, url=out['url'])
    return trackers.Found(t.id, issue, created=True), ''


def give(stream, key: str, found, note: str) -> str:
    """The run's workstream gets the issue `prepare` found; '' or the note saying why not."""
    return trackers.apply(stream, key, found, None) or note
