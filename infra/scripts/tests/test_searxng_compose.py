"""The search sidecar (`searxng`, AI Chat's and agents' `web_search`) has ONE settings text, inline
in both compose files, so dev and prod cannot drift and prod mounts nothing from the clone.

    python3 -m unittest discover -s infra/scripts/tests -p test_searxng_compose.py -v
"""

import os
import re
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
COMPOSES = ('docker-compose.prod.yml', 'docker-compose.yml')


def _read(name):
    with open(os.path.join(ROOT, name), encoding='utf-8') as f:
        return f.read()


def _top(text, key):
    """A top-level section's lines, up to the next top-level key."""
    m = re.search(rf'(?ms)^{key}:\n(.*?)(?=^\S)', text)
    return m.group(1) if m else ''


def _service(text, name):
    services = _top(text, 'services')
    m = re.search(rf'(?ms)^  {name}:\n(.*?)(?=^  [a-z][\w-]*:\n|\Z)', services)
    return m.group(1) if m else ''


class OneSettingsText(unittest.TestCase):
    def test_dev_and_prod_carry_the_same_settings(self):
        dev, prod = (
            _top(_read(c), 'configs') for c in ('docker-compose.yml', 'docker-compose.prod.yml')
        )
        self.assertIn('searxng_settings:', prod)
        self.assertIn('- json', prod, 'web_search asks for JSON; without it SearXNG answers 403')
        self.assertEqual(dev, prod)

    def test_the_service_reads_it_and_publishes_no_port(self):
        for compose in COMPOSES:
            block = _service(_read(compose), 'searxng')
            self.assertIn('source: searxng_settings', block, compose)
            self.assertIn('target: /etc/searxng/settings.yml', block, compose)
            self.assertNotIn('ports:', block, compose)
            self.assertNotRegex(block, r'image: searxng/searxng:latest', compose)


if __name__ == '__main__':
    unittest.main()
