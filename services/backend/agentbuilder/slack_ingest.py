"""What a Slack event does once its sender is trusted. Two doors reach here: the signed HTTP
webhook (`api_workflow_slack`, Varic's app) and a Socket Mode listener
(`devtools.agents_socket`, a workspace's own app). The listener needs no signature: Slack
itself opened that socket to the app-level token. Every message and mention goes to the
agents' inbox.
"""


def ingest_event(payload: dict, socket: bool = False) -> dict:
    """An Events API envelope (`{team_id, api_app_id, event_id, event}`): lifecycle, message
    or mention. `socket`: it came over an own app's socket, not Varic's signed webhook."""
    from devtools import agents_inbox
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
    if kind not in ('message', 'app_mention'):
        return {'ok': True, 'ignored': f'event {kind}'}
    # A message, a direct message, an edit or an @mention: agents listen (needs the app's
    # message.channels / message.groups / message.im subscriptions).
    got = inbound(event, team, payload.get('api_app_id') or '')
    if got is None:
        return {'ok': True, **({'ignored': 'bot message'} if from_app(event) else {})}
    what, body, key = got  # a resend is the same key: the inbox dedupes it
    agents_inbox.post(agents_inbox.Source.SLACK, key=key, payload={**body, 'kind': what})
    return {'ok': True}


def _heard(team: str) -> None:
    """Varic's app reached us for `team`: what "listening" shows for an Add to Slack row."""
    from django.utils import timezone

    from .models import Connection

    Connection.objects.filter(integration='slack', public_config__team_id=team,
                              public_config__has_key='installed_by').update(
        listened_at=timezone.now())  # fmt: skip
