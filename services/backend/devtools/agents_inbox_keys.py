"""Each source's own id for an AgentEvent (its `key`, unique per source): one spelling per source,
built here only. '' = the source gave none, so nothing is deduped. Pure: imports nothing of the
agents family."""

import hashlib

MOST = 150  # of a sender's own id; the column holds 200


def slack(kind: str, team, channel, ts, edited_from: str | None = None) -> str:
    """`kind` (mention, message, or app: another app's post) is in it: Slack sends an @mention
    twice, once as each."""
    was = hashlib.sha1(edited_from.encode()).hexdigest()[:10] if edited_from is not None else ''
    return f'{kind}:{team}:{channel}:{ts}:{was}'


def teams(tenant, conversation, activity_id) -> str:
    """Teams retries a delivery it got no quick answer to, with the same activity id. A
    conversation id can run past the column, so it goes in hashed."""
    conv = hashlib.sha256(conversation.encode()).hexdigest()[:32]
    return f'{tenant}:{activity_id[: MOST - 80]}:{conv}'


def webhook(trigger_id: int, delivery: str) -> str:
    return f'{trigger_id}:{delivery[:MOST]}' if delivery else ''


def app(agent_id: int, idempotency: str) -> str:
    return f'{agent_id}:{idempotency[:MOST]}' if idempotency else ''


def schedule(trigger_id: int, slot) -> str:
    """The `next_fire_at` a tick claimed."""
    return f'{trigger_id}:{slot.isoformat()}'


def proactive(agent_id: int, now) -> str:
    return f'{agent_id}:{now:%Y-%m-%dT%H:%M}'


def of(pk: int) -> str:
    """A row's id: the HostWork of a check or a background command, the turn a review follows,
    the approval card answered."""
    return str(pk)
