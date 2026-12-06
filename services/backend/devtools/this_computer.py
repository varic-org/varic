"""On this computer every hosted workspace is its own, as in Slack: what is stored here
belongs to the hosted workspace that was active when it was made -- `cloud_workspace_id`,
filled from `team_link` and never sent by the page. Projects, agents, landing chats,
integrations (the Slack paste, my GitHub), the Claude sign-in, just-me keys, the ChatGPT
sign-in, the model server and skills: none of Acme's reaches Beta.

What is VIEWED and what RUNS are two questions. The page lists and opens the active
workspace's rows alone. Work runs for every workspace the person is signed in to and still a
member of (`runs_q`, `may_run`): an Acme agent's schedule fires while Beta is active, and it
spends Acme's keys, connections and team pass alone -- while it runs, `tag()` is Acme's
(`acting_for`). Signed out, only what was made signed out shows and runs.

Desktop only (`VARIC_HOST_TOKEN`); on hosted the tag stays NULL and nothing is filtered.
"""

import functools
from contextlib import contextmanager
from contextvars import ContextVar

from django.conf import settings
from django.db.models import Q

from . import team_link

_VIEW = object()
#: The workspace the work at hand runs for; `_VIEW` (the default): what the page shows.
_acting = ContextVar('this_computer_acting', default=_VIEW)


def _desktop() -> bool:
    return bool(getattr(settings, 'VARIC_HOST_TOKEN', ''))


def active_workspace_id() -> int | None:
    link = team_link.current()
    return link.workspace_id if link else None


def tag() -> int | None:
    """The tag a row made now carries (the tagged models' `default`), and the one every read
    on this computer asks for: the workspace the work at hand runs for, else the active one.
    None on hosted, and here while signed out."""
    if not _desktop():
        return None
    acting = _acting.get()
    return active_workspace_id() if acting is _VIEW else acting


def scope_q(prefix: str = '') -> Q:
    """Rows of the workspace `tag()` names, as a filter (with `prefix`, on a row pointing at one)."""
    return Q(**{f'{prefix}cloud_workspace_id': tag()}) if _desktop() else Q()


def visible(qs):
    return qs.filter(scope_q())


def belongs(row) -> bool:
    """Whether `row` (a project, an agent) is the workspace `tag()` names: only then may it
    spend that workspace's accounts here. None (no such row) belongs."""
    return not _desktop() or row is None or row.cloud_workspace_id == tag()


def _running() -> set:
    members = team_link.member_ids()
    return members or ({None} if team_link.current() is None else set())


def runs_q(prefix: str = '') -> Q:
    """Rows whose work runs here, whichever workspace is active: those of every workspace the
    person is signed in to and a member of; signed out, those made signed out."""
    if not _desktop():
        return Q()
    tags = _running()
    q = Q(**{f'{prefix}cloud_workspace_id__in': tags - {None}})
    return q | Q(**{f'{prefix}cloud_workspace_id__isnull': True}) if None in tags else q


def may_run(row) -> bool:
    return not _desktop() or row.cloud_workspace_id in _running()


def may_run_work(work) -> bool:
    """Whether a unit of work may be claimed here now: its owner's workspace runs here. After
    a restart nothing is held until the app pushes, so a tagged workspace's unit waits."""
    if not _desktop():
        return True
    from .execution import owner_of

    owner = owner_of(work)
    return owner is None or may_run(owner)


def strays() -> dict:
    """{workspace id: ''} of every live agent turn whose workspace no longer runs here: what
    a push cannot name as dropped when this process held nothing before it (a restart)."""
    from .agents import ACTIVE
    from .models import AgentTurn

    live = AgentTurn.objects.filter(status__in=ACTIVE).exclude(runs_q('agent__'))
    tags = set(live.values_list('agent__cloud_workspace_id', flat=True)) - {None}
    return dict.fromkeys(tags, '')


def not_here(agent) -> str:
    return (f'Agent "{agent.name}" does not run on this computer: you are not signed in to its '
            'workspace here, or no longer a member of it.')  # fmt: skip


@contextmanager
def running(agent):
    """`acting_for(agent)`, where its work may run; ValueError (`not_here`) where it may not."""
    if not may_run(agent):
        raise ValueError(not_here(agent))
    with acting_for(agent):
        yield


def runs_as(fn):
    """`fn(agent, ...)` under `running(agent)`."""

    @functools.wraps(fn)
    def run(agent, *args, **kwargs):
        with running(agent):
            return fn(agent, *args, **kwargs)

    return run


def _tag_of(row):
    return getattr(row, 'cloud_workspace_id', None)


@contextmanager
def acting_for(row):
    """Within: `tag()` is `row`'s workspace -- the keys, connections and rows its work reaches
    (None: the work of no workspace, made signed out)."""
    token = _acting.set(_tag_of(row)) if _desktop() else None
    try:
        yield
    finally:
        if token is not None:
            _acting.reset(token)


def act_for(row) -> None:
    """`acting_for` for the rest of this request (`Middleware` puts it back)."""
    if _desktop():
        _acting.set(_tag_of(row))


class Middleware:
    """A request starts viewing the active workspace and leaves nothing behind for the next
    one on its thread."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = _acting.set(_VIEW)
        try:
            return self.get_response(request)
        finally:
            _acting.reset(token)


def stop(dropped: dict) -> None:
    """The workspaces in `dropped` ({id: name}) no longer run here: their agents' queued and
    running turns end, each saying why."""
    from . import host_work
    from .agents import ACTIVE, settle
    from .models import AgentTurn, HostWork

    for workspace_id, name in dropped.items():
        name = name or 'its workspace'
        why = (f'Stopped: you are no longer signed in to {name} on this computer, or no longer '
               'a member of it, so its agents do not run here.')  # fmt: skip
        live = AgentTurn.objects.filter(agent__cloud_workspace_id=workspace_id, status__in=ACTIVE)
        # Newest first: settling a turn starts its chat's next waiting one, already settled.
        for turn in live.select_related('agent', 'work').order_by('-id'):
            work = turn.work
            if work is not None and work.state == HostWork.State.QUEUED:
                host_work.finish(work, state=HostWork.State.FAILED, reason=why,
                                 error_kind='stopped')  # fmt: skip
            elif work is not None:
                HostWork.objects.filter(pk=work.pk).update(cancel_requested=True)
            settle(turn, AgentTurn.Status.FAILED, error=why)


#: Each tagged table and the migration that gave it the tag.
_TAGGED_BY = {
    ('devtools', 'Project'): ('devtools', '0171_cloud_workspace_tag'),
    ('devtools', 'Agent'): ('devtools', '0171_cloud_workspace_tag'),
    ('devtools', 'DevToolsConversation'): ('devtools', '0172_conversation_cloud_sync'),
    ('devtools', 'WorkspaceCredential'): ('devtools', '0177_workspace_isolation'),
    ('devtools', 'WorkspaceModelUse'): ('devtools', '0189_workspace_model_use'),
    ('agentbuilder', 'Connection'): ('agentbuilder', '0025_workspace_isolation'),
    ('agentbuilder', 'Skill'): ('agentbuilder', '0025_workspace_isolation'),
}


def adopt_untagged(workspace_id: int) -> None:
    """Rows made before any workspace was pushed, and rows made before their table carried the
    tag, belong to the workspace pushed next. Any other untagged row was made signed out: it is
    no workspace's, and a later push -- another workspace, another account -- never takes it."""
    from django.apps import apps
    from django.db import transaction
    from django.db.migrations.recorder import MigrationRecorder

    models = {key: apps.get_model(*key) for key in _TAGGED_BY}
    first = not any(m.objects.filter(cloud_workspace_id__isnull=False).exists()
                    for m in models.values())  # fmt: skip
    applied = {(r.app, r.name): r.applied for r in MigrationRecorder.Migration.objects.all()}
    with transaction.atomic():
        for key, m in models.items():
            rows = m.objects.filter(cloud_workspace_id__isnull=True)
            if not first:
                tagged_at = applied.get(_TAGGED_BY[key])
                rows = rows.filter(created_at__lt=tagged_at) if tagged_at else rows.none()
            if m.__name__ == 'WorkspaceCredential':
                _merge_credentials(rows, workspace_id)
            elif m.__name__ == 'Connection':
                _drop_taken_slots(rows, workspace_id)
            elif m.__name__ == 'WorkspaceModelUse':
                _drop_used_again(rows, workspace_id)
            rows.update(cloud_workspace_id=workspace_id)


def _merge_credentials(rows, workspace_id: int) -> None:
    """An untagged row whose workspace already has one under `workspace_id` folds into it: the
    tagged row keeps what it holds, and takes what it lacks."""
    for old in rows:
        new = type(old).objects.filter(workspace_id=old.workspace_id,
                                       cloud_workspace_id=workspace_id).first()  # fmt: skip
        if new is None:
            continue
        new.extra_provider_keys = {**old.extra_provider_keys, **new.extra_provider_keys}
        new.chatgpt_auth_enc = new.chatgpt_auth_enc or old.chatgpt_auth_enc
        new.endpoint_enc = new.endpoint_enc or old.endpoint_enc
        new.save()
        old.delete()


def _drop_used_again(rows, workspace_id: int) -> None:
    """An untagged "Used before" row whose model the workspace already lists under
    `workspace_id` goes: one row a model, and the tagged one is the later use."""
    held = rows.model.objects.filter(cloud_workspace_id=workspace_id)
    taken = set(held.values_list('workspace_id', 'provider', 'model'))
    for old in rows:
        if (old.workspace_id, old.provider, old.model) in taken:
            old.delete()


#: What a workspace holds one of here: one GitHub, one Slack, one Anthropic account.
ONE_PER_SLOT = ('github', 'slack', 'anthropic')


def _drop_taken_slots(rows, workspace_id: int) -> None:
    """Where adopting `rows` would give the workspace two of a slot (`ONE_PER_SLOT`), one
    stays, tagged or not: the usable one, then the enabled, then the most recently updated --
    an expired or disabled row never displaces a live one. The rest go."""
    from credentials_core import row_state, usable

    def rank(row):
        state = usable(row_state(row.public_config or {}, row.integration, 'cloud'))
        return state, row.enabled, row.updated_at, row.pk

    slots = {}
    for row in rows.filter(project__isnull=True, integration__in=ONE_PER_SLOT):
        slots.setdefault((row.workspace_id, row.integration), []).append(row)
    held = rows.model.objects.filter(cloud_workspace_id=workspace_id, project__isnull=True)
    for row in held.filter(integration__in=ONE_PER_SLOT):
        if (key := (row.workspace_id, row.integration)) in slots:
            slots[key].append(row)
    for group in slots.values():
        for loser in sorted(group, key=rank, reverse=True)[1:]:
            loser.delete()
