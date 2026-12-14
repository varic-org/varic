import functools
import importlib.resources
from zoneinfo import ZoneInfo

from ninja.errors import HttpError

from .. import agent_usage
from ..schemas import AgentUsageReport
from .agents import _agent, router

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


@router.get('/{agent_id}/usage/', response=AgentUsageReport)
def get_usage(request, agent_id: int, days: int = 30, tz: str = 'UTC'):
    """What the agent's turns cost over the last 7, 30 or 90 days, by day in the viewer's zone."""
    agent = _agent(request, agent_id)
    if days not in RANGES:
        raise HttpError(400, f'days must be one of {", ".join(map(str, RANGES))}.')
    try:
        zone = ZoneInfo(current_zone(tz))
    except (KeyError, ValueError, OSError):
        raise HttpError(400, f'"{tz}" is not a time zone.') from None
    return agent_usage.report(agent, days, zone, request.user.pk)
