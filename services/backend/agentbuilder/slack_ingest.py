"""What a Slack event or button click does once its sender is trusted. Two doors reach here:
the signed HTTP webhooks (`api_workflow_slack`, Varic's app) and a Socket Mode listener
(`devtools.agents_socket`, a workspace's own app). The listener needs no signature: Slack
itself opened that socket to the app-level token.

`workflow`: an @mention no agent takes goes on to the Slack workflow (`process_slack_mention`).
True on a server; this computer has no workflow lane for Slack and keeps today's path, every
message and mention to the agents' inbox alone.
"""

from core import background


def ingest_event(payload: dict, workflow: bool = True, socket: bool = False) -> dict:
    """An Events API envelope (`{team_id, api_app_id, event_id, event}`): lifecycle, message
    or mention. `socket`: it came over an own app's socket, not Varic's signed webhook."""
    from devtools import agents_inbox
    from devtools import agents_inbox_keys as keys
    from devtools.agents_slack_apps import from_app
    from devtools.agents_slack_in import inbound

    event = payload.get('event') or {}
    team = payload.get('team_id')
    kind = event.get('type')
    # Lifecycle: the workspace removed the app / revoked its token. MARK the connections
    # dead — never delete them (see `api_workflow_slack._mark_grant_expired`).
    if not socket and team:
        _heard(team)
    if kind in ('app_uninstalled', 'tokens_revoked'):
        if team:
            from .api_workflow_slack import _mark_grant_expired

            # Only the app that was removed: an own app and Varic's may share a team.
            n = _mark_grant_expired(team, payload.get('api_app_id') or '', own=socket)
            print(f'[slack] {kind} for team {team} — {n} connection(s) now expired', flush=True)
        return {'ok': True}
    if kind == 'message' or (kind == 'app_mention' and (not workflow or from_app(event))):
        # A message, a direct message or an edit: only agents listen (needs the app's
        # message.channels / message.groups / message.im subscriptions). Another app's post too,
        # when it mentions the bot: it never starts a workflow.
        got = inbound(event, team, payload.get('api_app_id') or '')
        if got is None:
            return {'ok': True, **({'ignored': 'bot message'} if from_app(event) else {})}
        what, body, key = got  # a resend is the same key: the inbox dedupes it
        agents_inbox.post(agents_inbox.Source.SLACK, key=key, payload={**body, 'kind': what})
        return {'ok': True}
    if kind != 'app_mention':
        return {'ok': True, 'ignored': f'event {kind}'}
    channel, ts = event.get('channel') or '', event.get('ts') or ''
    # An agent takes the mention when its trigger names the channel or it answers the thread
    # (devtools/agents_slack.py); any other goes on to the workflow. A resend is the same key.
    body = {
        'team_id': team,
        'channel': channel,
        'ts': ts,
        'thread_ts': event.get('thread_ts') or ts,
        'user': event.get('user'),
        'text': event.get('text') or '',
        'event_id': payload.get('event_id') or '',
        'files': (inbound(event, team) or ('', {}))[1].get('files') or [],
    }
    agents_inbox.post(agents_inbox.Source.SLACK, key=keys.slack('mention', team, channel, ts),
                      payload={**body, 'kind': 'mention', 'otherwise': 'workflow'})  # fmt: skip
    return {'ok': True}


def _heard(team: str) -> None:
    """Varic's app reached us for `team`: what "listening" shows for an Add to Slack row."""
    from django.utils import timezone

    from .models import Connection

    Connection.objects.filter(integration='slack', public_config__team_id=team,
                              public_config__has_key='installed_by').update(
        listened_at=timezone.now())  # fmt: skip


def ingest_interaction(payload: dict) -> dict:
    """A `block_actions` click: Approve / Reject settle a run, Show technical details reveals
    one. Acked at once; the work is queued."""
    from .slack import (
        APPROVE_ACTION,
        APPROVE_ISSUE_ACTION,
        REJECT_ACTION,
        SHOW_DETAILS_ACTION,
        approve_choice,
        parse_details_value,
    )
    from .tasks import process_slack_interaction, process_slack_show_details

    if payload.get('type') != 'block_actions':
        return {'ok': True}
    action = (payload.get('actions') or [{}])[0]
    action_id = action.get('action_id')
    who = payload.get('user') or {}
    team_id = (payload.get('team') or {}).get('id')  # tenant binding for either settle
    if action_id == SHOW_DETAILS_ACTION:
        # Reveals text this run already produced — no settle, no spend, no lock. The
        # channel and thread come off the message the button lives in, and they are the
        # PRIMARY address: the detail is posted into that thread (2026-09-14), with the
        # response_url kept as the fallback for when the post cannot happen.
        ref = parse_details_value(action.get('value'))
        if ref is None:
            return {'ok': True, 'ignored': 'bad details ref'}
        run_id, node_id = ref
        message = payload.get('message') or {}
        background.submit(
            process_slack_show_details,
            run_id,
            # The reply step re-publishes the detail under `details` on its own outputs, so
            # the button never has to carry the text and the field never has to be guessed.
            f'{node_id}.details',
            payload.get('response_url'),
            (payload.get('channel') or {}).get('id'),
            message.get('thread_ts') or message.get('ts'),
            team_id,
        )
        return {'ok': True}
    picked = str(action_id or '').startswith(APPROVE_ISSUE_ACTION)
    if action_id not in (APPROVE_ACTION, REJECT_ACTION) and not picked:
        return {'ok': True, 'ignored': 'unknown action'}
    parsed = approve_choice(action.get('value'))
    if parsed is None:
        return {'ok': True, 'ignored': 'bad run id'}
    run_id, choice = parsed
    background.submit(
        process_slack_interaction,
        run_id,
        action_id != REJECT_ACTION,
        payload.get('response_url'),
        who.get('username') or who.get('name') or who.get('id') or 'someone',
        team_id,
        who.get('id'),  # slack user id, for the approver allowlist
        *([choice] if picked and choice else []),  # the issue the thread's work implements
    )
    return {'ok': True}
