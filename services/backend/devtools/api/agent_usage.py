import functools
import importlib.resources
from zoneinfo import ZoneInfo

from ninja.errors import HttpError

from .. import agent_usage, agent_usage_people, agents
from ..models import WorkspaceMembership
from ..schemas import AgentUsageReport, UsagePerson
from .agents import _agent, _listed, router

ADMINS = (WorkspaceMembership.Role.OWNER, WorkspaceMembership.Role.ADMIN)

RANGES = (7, 30, 90)


@functools.cache
def _links() -> dict:
    """Old zone name -> its current one ("Asia/Calcutta" -> "Asia/Kolkata"), from the zone
    database's own link lines. Python's tzdata still knows the old names; Debian 13's does not
    (they moved to tzdata-legacy), and Postgres 16 on it refuses them, so a viewer whose
    computer reports one got a 500 on this page."""
    try:
        text = importlib.resources.files('tzdata').joinpath('zoneinfo/tzdata.zi').read_text()
    except (ModuleNotFoundError, OSError):
        return {}
    return {
        parts[2]: parts[1]
        for parts in (line.split() for line in text.splitlines() if line.startswith('L '))
        if len(parts) == 3
    }


def current_zone(name: str) -> str:
    """The name the database knows for `name`: itself, or what an old alias now points at."""
    return _links().get(name, name)


def _zone(days: int, tz: str) -> ZoneInfo:
    if days not in RANGES:
        raise HttpError(400, f'days must be one of {", ".join(map(str, RANGES))}.')
    try:
        return ZoneInfo(current_zone(tz))
    except (KeyError, ValueError, OSError):
        raise HttpError(400, f'"{tz}" is not a time zone.') from None


def _admin(request, workspace_id) -> bool:
    """Per-person cost and emails are for the workspace's owners and admins alone."""
    return WorkspaceMembership.objects.filter(
        workspace_id=workspace_id, user=request.user,
        status=WorkspaceMembership.Status.ACTIVE, role__in=ADMINS,
    ).exists()  # fmt: skip


@router.get('/usage/people/', response=list[UsagePerson])
def get_people(request, days: int = 30, tz: str = 'UTC'):
    """Per person, what the active workspace's agents ran for them over the last 7, 30 or 90 days."""
    from .. import api

    zone = _zone(days, tz)
    if not _admin(request, api.active_workspace(request)):
        raise HttpError(403, 'Only workspace owners and admins see usage per person.')
    since = agent_usage.window(days, zone)[1]
    return agent_usage_people.people(_listed(request, agents.visible(request.user)), since)


@router.get('/{agent_id}/usage/', response=AgentUsageReport)
def get_usage(request, agent_id: int, days: int = 30, tz: str = 'UTC'):
    """What the agent's turns cost over the last 7, 30 or 90 days, by day in the viewer's zone."""
    agent = _agent(request, agent_id)
    report = agent_usage.report(agent, days, _zone(days, tz), request.user)
    if not _admin(request, agent.workspace_id):
        report['by_person'] = []
    return report
