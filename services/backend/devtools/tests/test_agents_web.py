"""An agent's Web switch (`agents_web`): off by default; on, and with Internet access, the box is
offered `web_search` and `web_fetch` and Varic runs them; without Internet access they are
refused; 20 pages a turn; and a name that is none of Varic's tools runs nothing.

The web is faked (`setup_core.webread.fetch`); nothing leaves this process.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_agents_web"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from unittest import mock

from django.test import override_settings

from devtools.models import Agent
from devtools.tests.test_cloud_agents import AgentCase, _bearer
from setup_core.webread import Page

PAGE = Page('https://docs.example.com/', 200, 'Install with make.', False)


@override_settings(VARIC_SEARXNG_URL='')
class WebSwitchTests(AgentCase):
    def set(self, **fields):
        Agent.objects.filter(pk=self.agent['id']).update(**fields)

    def spec(self):
        self.turn()
        work = self.claim()
        got = self.client.get(f'/api/devtools/host/work/{work}/agent/', **_bearer(self.box))
        self.assertEqual(got.status_code, 200, got.content)
        return work, got.json()

    def call(self, work, tool, given):
        url = f'/api/devtools/host/work/{work}/agent/tools/'
        return self.post(url, {'tool': tool, 'input': given}, **_bearer(self.box)).json()

    def test_off_by_default(self):
        _, spec = self.spec()
        self.assertNotIn('web', spec['varic_tools'])

    def test_web_with_internet_access_is_offered_and_never_a_harness_tool(self):
        self.set(tools=['read', 'web'], network=True)
        _, spec = self.spec()
        self.assertIn('web', spec['varic_tools'])
        self.assertNotIn('web', spec['agent']['tools'])
        self.assertIn('web_fetch', spec['agent']['instructions'])

    def test_a_box_older_than_the_web_group_is_not_offered_it(self):
        self.set(tools=['read', 'web'], network=True)
        type(self.box).objects.filter(pk=self.box.pk).update(agent_version='1.0.13')
        _, spec = self.spec()
        self.assertNotIn('web', spec['varic_tools'])

    def test_a_current_or_dev_box_is_offered_it(self):
        self.set(tools=['read', 'web'], network=True)
        for version in ('1.0.14', '', 'dev'):
            with self.subTest(version=version):
                type(self.box).objects.filter(pk=self.box.pk).update(agent_version=version)
                _, spec = self.spec()
                self.assertIn('web', spec['varic_tools'])

    def test_web_without_internet_access_is_not_offered_and_a_call_is_refused(self):
        self.set(tools=['read', 'web'], network=False)
        work, spec = self.spec()
        self.assertNotIn('web', spec['varic_tools'])
        with mock.patch('setup_core.webread.fetch', return_value=PAGE) as fetch:
            got = self.call(work, 'mcp__varic__web_fetch', {'url': PAGE.url})
        self.assertIn('needs Internet access', got['error'])
        fetch.assert_not_called()

    def test_twenty_pages_a_turn(self):
        self.set(tools=['web'], network=True)
        work, _ = self.spec()
        with mock.patch('setup_core.webread.fetch', return_value=PAGE):
            for _ in range(20):
                got = self.call(work, 'web_fetch', {'url': PAGE.url})
                self.assertIn('Install with make.', got['text'])
            got = self.call(work, 'web_fetch', {'url': PAGE.url})
        self.assertEqual(got['error'], 'You have used all 20 web pages for this turn.')
        self.assertIn('[unavailable]', self.call(work, 'web_search', {'queries': ['q']})['text'])

    def test_a_name_that_is_none_of_varics_tools_runs_nothing(self):
        work, _ = self.spec()
        with mock.patch('requests.request') as call:
            got = self.call(work, 'mcp__varic__web_crawl', {'path': '/user'})
        self.assertIn('is not one of Varic’s tools', got['error'])
        call.assert_not_called()
