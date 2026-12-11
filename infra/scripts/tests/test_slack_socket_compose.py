"""The Cloud connection's own Slack apps listen in ONE process of their own: `slack-socket`.

A web worker must never hold a Slack socket (three gunicorn workers would open every app's
socket three times, and a restart drops them all), so the listener is a compose service, and
the self-host install runs docker-compose.prod.yml as it is. Both compose files hold it:
local dev must match what is deployed. Read as text, like test_renderer_compose.py.

Run: python3 -m unittest discover -s infra/scripts/tests -p 'test_slack_socket_compose.py'
"""

import unittest

from test_renderer_compose import COMPOSES, _read, _service


class SlackSocketService(unittest.TestCase):
    def test_each_compose_runs_the_listener_as_its_own_service(self):
        for compose in COMPOSES:
            with self.subTest(compose=compose):
                svc = _service(compose, 'slack-socket')
                self.assertIn('command: python manage.py slack_socket', svc)
                self.assertNotIn('replicas', svc)  # one process holds every socket
                self.assertIn('- db', svc)
                self.assertIn('"slack_socket", "--healthy"', svc)  # a deploy can see it

    def test_the_hosted_image_installs_the_slack_sdk(self):
        self.assertRegex(_read('services', 'backend', 'requirements.txt'), r'(?m)^slack-sdk==')


if __name__ == '__main__':
    unittest.main()
