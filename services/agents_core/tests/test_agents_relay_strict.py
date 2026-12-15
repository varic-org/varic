"""The agent sandbox's network relay blocks every private address, allowlist or not (R797 #7).

Run from services/:
    python -m unittest agents_core.tests.test_agents_relay_strict -v
"""

import json
import shutil
import subprocess
import unittest
from unittest import mock

from agents_core import sandbox
from credentials_core import private_reach


def _verdicts(js, ips):
    """`bad(ip)` for each ip, evaluated by node on the relay's own two lines."""
    lines = js.split('\n')
    head = next(i for i, line in enumerate(lines) if line.startswith('const NETS='))
    script = (
        '\n'.join(lines[head : head + 2])
        + f'\nconsole.log(JSON.stringify({json.dumps(ips)}.map(bad)))'
    )
    out = subprocess.run(['node', '-e', script], capture_output=True, text=True, check=True)
    return dict(zip(ips, json.loads(out.stdout), strict=True))


@unittest.skipUnless(shutil.which('node'), 'node runs the relay')
class RelayStaysStrictWithAList(unittest.TestCase):
    def test_a_listed_private_address_is_still_dropped(self):
        listed = private_reach.load('10.20.0.0/16, 100.64.0.0/10, 192.168.0.0/16', discovered=())
        with mock.patch.object(private_reach, '_installed', listed):
            relay = sandbox.RELAY_JS % ("'/run/varic/proxy.sock'", 1, 3128)
            got = _verdicts(
                relay,
                ['10.20.3.4', '100.101.1.2', '192.168.1.5', '172.31.255.255', '169.254.169.254',
                 '127.0.0.1', '0.0.0.0', '93.184.216.34', '172.32.0.1', '100.128.0.1', 'fd12::1'],
            )  # fmt: skip
        self.assertEqual(
            [ip for ip, bad in got.items() if not bad],
            ['93.184.216.34', '172.32.0.1', '100.128.0.1'],
        )


if __name__ == '__main__':
    unittest.main()
