"""How long nginx waits for the backend, per route.

python3 -m unittest test_nginx_timeouts -v   (from infra/scripts/tests)
"""

import unittest

import test_nginx_render as n


class RouteTimeouts(unittest.TestCase):
    def test_only_a_draft_turn_waits_as_long_as_its_client(self):
        """TURN_TIMEOUT_MS in agentsDraftService.ts; every other API call keeps the 120s."""
        _, nodes = n.render(self, 'uat.varic.ai', n.VARIC_EXTRAS, n.VARIC_CERTS)
        clocks = {}
        for _, _, kids in (node for node in nodes if node[0] == 'server'):
            for name, args, sub in kids:
                if name == 'location' and ' '.join(args) in ('/api/', '= /api/agents/draft/turn/'):
                    clocks.setdefault(' '.join(args), {}).update(
                        {k: a[0] for k, a, _ in sub if k.endswith(('read_timeout', 'send_timeout'))}
                    )
        self.assertEqual(
            clocks['= /api/agents/draft/turn/'],
            {'proxy_read_timeout': '900s', 'proxy_send_timeout': '900s'},
        )
        self.assertEqual(clocks['/api/'], {'proxy_read_timeout': '120s'})


if __name__ == '__main__':
    unittest.main()
