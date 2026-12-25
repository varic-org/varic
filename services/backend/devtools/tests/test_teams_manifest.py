"""The Teams app package: a manifest naming the workspace's own bot in teams, group chats and
direct messages, always asking for channel and chat read access, with its two icons.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_teams_manifest
"""

import io
import json
import zipfile

from django.test import SimpleTestCase, override_settings
from PIL import Image

from devtools import teams_manifest
from devtools.tests.test_teams_auth import APP, TeamsCase


@override_settings(PUBLIC_APP_URL='https://app.example.com')
class TeamsManifestTests(SimpleTestCase):
    def test_the_package_holds_the_manifest_and_icons_teams_asks_for(self):
        z = zipfile.ZipFile(io.BytesIO(teams_manifest.package(APP)))
        self.assertEqual(sorted(z.namelist()), ['color.png', 'manifest.json', 'outline.png'])
        self.assertEqual(Image.open(z.open('color.png')).size, (192, 192))
        outline = Image.open(z.open('outline.png')).convert('RGBA')
        self.assertEqual(outline.size, (32, 32))
        self.assertTrue(all(px[:3] == (255, 255, 255) for px in outline.getdata() if px[3]))
        m = json.loads(z.read('manifest.json'))
        self.assertEqual(m['manifestVersion'], teams_manifest.SCHEMA)
        self.assertIn(f'/v{teams_manifest.SCHEMA}/', m['$schema'])

    def test_it_names_the_bot_its_scopes_its_domain_and_channel_read(self):
        m = teams_manifest.manifest(APP)
        (bot,) = m['bots']
        self.assertEqual((bot['botId'], bot['scopes']), (APP, ['team', 'groupChat', 'personal']))
        self.assertTrue(bot['supportsFiles'])  # people can send it files in a direct message
        self.assertEqual(m['webApplicationInfo']['id'], APP)
        # Teams refuses a package without it.
        self.assertEqual(m['supportsChannelFeatures'], 'tier1')
        self.assertEqual(m['validDomains'], ['app.example.com'])
        self.assertEqual(m['authorization']['permissions']['resourceSpecific'],
                         [{'name': p, 'type': 'Application'} for p in (
                             'ChannelMessage.Read.Group', 'ChatMessage.Read.Chat',
                             'TeamMember.Read.Group', 'ChannelSettings.Read.Group')])  # fmt: skip
        self.assertEqual(m['id'], teams_manifest.manifest(APP)['id'])  # a re-download updates it


class TeamsManifestRouteTests(TeamsCase):
    def test_the_connected_workspace_downloads_its_package(self):
        r = self.client.get(f'/api/agents/teams/manifest/?workspace_id={self.project.workspace_id}')
        self.assertEqual((r.status_code, r['Content-Type']), (200, 'application/zip'))
        self.conn.delete()
        r = self.client.get(f'/api/agents/teams/manifest/?workspace_id={self.project.workspace_id}')
        self.assertEqual(r.status_code, 404)
