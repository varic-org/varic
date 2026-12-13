"""Run: infra/scripts/backend_tests.sh devtools.tests.test_agent_browser"""

from django.test import tag
from django.utils import timezone

from .. import agents_browser
from ..models import Agent, HostWork
from .test_workspace_agents import Case, _box


@tag('desktop')
class AgentBrowserTests(Case):
    def test_enable_queues_once_and_status_reports_failure_and_ready(self):
        box = _box(self.ws, 'browser-worker')
        response = self.create(box_id=box.pk)
        self.assertEqual(response.status_code, 200, response.content)
        url = f'/api/agents/{response.json()["id"]}/'

        def status():
            response = self.client.get(f'{url}browser/')
            self.assertEqual(response.status_code, 200, response.content)
            return response.json()

        worker = {'HTTP_AUTHORIZATION': f'Bearer {box.bearer}'}
        work_url = '/api/devtools/host/work/'

        def claim():
            response = self.client.get(
                '/api/devtools/host/next-work/?kinds=agents&protocol=2&caps=projectless', **worker
            )
            self.assertEqual(response.status_code, 200, response.content)
            return HostWork.objects.get(id=response.json()['work_id'])

        def result(work, **body):
            response = self.client.post(
                f'{work_url}{work.id}/result/', body, content_type='application/json', **worker
            )
            self.assertEqual(response.status_code, 200, response.content)

        self.assertEqual(status()['state'], 'disabled')
        self.assertFalse(HostWork.objects.exists())
        for _ in range(2):
            response = self.patch(url, {'tools': ['read', 'browser']})
            self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(status()['state'], 'installing')
        work = claim()
        self.assertEqual(HostWork.objects.count(), 1)
        response = self.client.get(f'{work_url}{work.id}/agent/', **worker)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json(), {'browser_install': work.params['browser_install']})
        result(work, ok=False, error='Download timed out.', error_kind='agent_failed')
        self.assertEqual(
            status(),
            {'state': 'failed', 'message': 'Download timed out. Save the agent to try again.'},
        )
        self.patch(url, {'tools': ['read', 'browser']})  # a save with Browser still on retries
        self.assertEqual(status()['state'], 'installing')
        retried = claim()
        self.assertNotEqual(retried.id, work.id)
        result(retried, ok=False, error='No runtime.', error_kind='agent_failed')
        agent = Agent.objects.get()
        agents_browser.enqueue(agent)  # a turn soon after does not hammer the worker
        self.assertEqual(status()['state'], 'failed')
        HostWork.objects.filter(id=retried.id).update(
            updated_at=timezone.now() - agents_browser.RETRY_AFTER
        )
        agents_browser.enqueue(agent)  # later, a turn tries again on its own
        self.assertEqual(status()['state'], 'installing')
        result(claim(), ok=False, error='No runtime.', error_kind='agent_failed')
        self.patch(url, {'tools': ['read']})
        self.assertEqual(status()['state'], 'disabled')
        self.patch(url, {'tools': ['read', 'browser']})
        result(claim(), ok=True)
        self.assertEqual(status()['state'], 'ready')
