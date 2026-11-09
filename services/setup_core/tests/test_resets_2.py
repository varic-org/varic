"""A host mount's card leads with what is mounted, and `/` or HOME is never the recommended yes
(R439). Verdict-only: nothing here runs a command.

Run: PYTHONPATH=services python -m unittest setup_core.tests.test_resets_2 -v
"""

import os
import unittest

from setup_core.ask_copy import permission_question, recommends


class HostMountCardTest(unittest.TestCase):
    def test_the_card_leads_with_the_mount(self):
        self.assertEqual(
            permission_question(['docker', 'run', '-v', '/:/h', 'alpine']),
            'Give a container your Mac’s `/` — it can read and change everything there. Start it '
            'with docker on this Mac?',
        )

    def test_root_or_home_is_never_the_recommended_yes(self):
        home = os.path.expanduser('~')
        for argv in (
            ['docker', 'run', '-v', '/:/h', 'alpine'],
            ['docker', 'run', '-v', '~:/h', 'alpine'],
            ['docker', 'run', '-v', f'{home}:/h', 'alpine'],
            ['docker', 'run', '--mount', f'type=bind,src={home},dst=/h', 'alpine'],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(recommends(argv), 'no')
        self.assertEqual(recommends(['docker', 'run', '-v', 'pgdata:/data', 'postgres']), 'yes')


if __name__ == '__main__':
    unittest.main()
