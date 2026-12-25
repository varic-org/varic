"""The Teams app package a workspace uploads to Teams: manifest.json and its two icons, zipped.
It names the workspace's own bot, always asks for channel and chat read access (resource-
specific consent, granted when the app is added to a team), and lets the bot work in teams,
group chats and direct messages, where people can send it files."""

from __future__ import annotations

import io
import json
import uuid
import zipfile
from pathlib import Path
from urllib.parse import urlparse

SCHEMA = '1.30'  # the newest generally available Teams manifest schema
ICONS = Path(__file__).parent / 'teams_app'
RSC = ('ChannelMessage.Read.Group', 'ChatMessage.Read.Chat', 'TeamMember.Read.Group',
       'ChannelSettings.Read.Group')  # fmt: skip
WEB = 'https://varic.ai'


def manifest(app_id: str, name: str = 'Varic') -> dict:
    from django.conf import settings

    host = urlparse(settings.PUBLIC_APP_URL or '').hostname or ''
    return {
        '$schema': f'https://developer.microsoft.com/json-schemas/teams/v{SCHEMA}/MicrosoftTeams.schema.json',
        'manifestVersion': SCHEMA,
        'version': '1.1.0',
        # The same app id for the same bot, so a fresh download updates the uploaded app.
        'id': str(uuid.uuid5(uuid.NAMESPACE_URL, f'varic-teams:{app_id}')),
        'developer': {'name': 'Varic', 'websiteUrl': WEB, 'privacyUrl': f'{WEB}/privacy',
                      'termsOfUseUrl': f'{WEB}/terms'},
        'name': {'short': name[:30], 'full': f'{name} agents'[:100]},
        'description': {'short': 'Your Varic agents in Teams',
                        'full': 'Mention the bot in a channel, or message it, and the Varic agent '
                                'set up for it answers in the thread.'},
        'icons': {'color': 'color.png', 'outline': 'outline.png'},
        'accentColor': '#5E5CE6',
        'bots': [{'botId': app_id, 'scopes': ['team', 'groupChat', 'personal'],
                  'supportsFiles': True, 'isNotificationOnly': False}],
        'validDomains': [host] if host else [],
        'webApplicationInfo': {'id': app_id, 'resource': f'api://{host or "varic"}/{app_id}'},
        # Teams refuses a package without it: the bot works in shared and private channels too.
        'supportsChannelFeatures': 'tier1',
        'authorization': {'permissions': {'resourceSpecific': [
            {'name': p, 'type': 'Application'} for p in RSC
        ]}},
    }  # fmt: skip


def package(app_id: str, name: str = 'Varic') -> bytes:
    """The zip Teams takes: the manifest and the icons at its root."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('manifest.json', json.dumps(manifest(app_id, name), indent=2))
        for icon in ('color.png', 'outline.png'):
            z.write(ICONS / icon, icon)
    return out.getvalue()
