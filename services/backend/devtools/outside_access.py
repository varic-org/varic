"""Who agents answer from a chat app (`Workspace.outside_access`). A person asking from Slack or
Teams passes `check` before anything shows or runs for them; one refused gets no run and no usage,
only -- when they spoke to the agent -- a line saying who to ask for an invite. Webhooks are not
gated: their secret URL is the permission."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime, timedelta

from django.db import transaction
from django.utils import timezone

from . import outside_people
from .models import OutsidePerson, Workspace

REFUSED = (
    "You're not a member of this Varic workspace, so I can't help here. Ask {who} to invite you."
)
NOT_A_MEMBER = 'Not a member of this workspace.'
TOLD = timedelta(hours=1)  # one refusal line per person per thread in this long


def members_only(agent) -> bool:
    return agent.workspace.outside_access == Workspace.OutsideAccess.MEMBERS


def check(agent, said: dict | None, *, asked: bool = False, thread: dict | None = None,
          say: Callable[[str], None] | None = None) -> OutsidePerson | None:  # fmt: skip
    """Raises inbox.Drop when the agent may not answer the person `said` names. The person,
    recorded, when its workspace takes members only; else None. `asked`: they spoke to the agent
    in `thread` (a mention, a direct message), so `say` tells them who to ask."""
    from . import agents_inbox as inbox

    if said is None or not members_only(agent):
        return None
    person = outside_people.record(agent.workspace_id, said)
    if outside_people.allows(agent, person):
        return person
    if not asked or say is None or person is None or not _first_told(person, thread or {}):
        raise inbox.Drop(NOT_A_MEMBER)
    from .agents_sources_withheld import who_to_ask

    text = REFUSED.format(who=who_to_ask(agent.workspace))
    raise inbox.Drop(NOT_A_MEMBER, then=lambda: say(text))


def _first_told(person: OutsidePerson, thread: dict) -> bool:
    """Whether this is the hour's first refusal for the person in this thread. Kept on the person
    under its row lock, so of workers handling messages at once only one says it."""
    where = hashlib.sha256(json.dumps(thread, sort_keys=True).encode()).hexdigest()[:24]
    now = timezone.now()
    with transaction.atomic():
        p = OutsidePerson.objects.select_for_update().get(pk=person.pk)
        told = {k: at for k, at in (p.told or {}).items()
                if now - datetime.fromisoformat(at) < TOLD}  # fmt: skip
        first = where not in told
        if first:
            told[where] = now.isoformat()
        if first or told != p.told:
            OutsidePerson.objects.filter(pk=p.pk).update(told=told)
    return first


def email_gaps(workspace) -> list[str]:
    """The chat apps (by id) whose connection here can't give Varic people's emails, so their
    members can't be recognised: Slack installed without users:read.email, Teams refusing to
    name a conversation's members (in the last day, with no answer since: `teams_client.refusing`)."""
    from . import agents_slack, agents_teams, teams_client
    from .credresolve.store import scope_q

    gaps = []
    slack = agents_slack._rows().filter(scope_q(None, workspace)).first()
    granted = slack and (slack.public_config or {}).get('slack_scopes')
    if isinstance(granted, str) and 'users:read.email' not in granted.split(','):
        gaps.append('slack')
    teams = agents_teams._rows().filter(scope_q(None, workspace)).first()
    if teams and teams_client.refusing(teams):
        gaps.append('teams')
    return gaps
