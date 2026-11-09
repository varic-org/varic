from zoneinfo import ZoneInfo

from ninja.errors import HttpError

from .. import agent_usage
from ..schemas import AgentUsageReport
from .agents import _agent, router

RANGES = (7, 30, 90)


@router.get('/{agent_id}/usage/', response=AgentUsageReport)
def get_usage(request, agent_id: int, days: int = 30, tz: str = 'UTC'):
    """What the agent's turns cost over the last 7, 30 or 90 days, by day in the viewer's zone."""
    agent = _agent(request, agent_id)
    if days not in RANGES:
        raise HttpError(400, f'days must be one of {", ".join(map(str, RANGES))}.')
    try:
        zone = ZoneInfo(tz)
    except (KeyError, ValueError, OSError):
        raise HttpError(400, f'"{tz}" is not a time zone.') from None
    return agent_usage.report(agent, days, zone)
