"""A worker reads its own private-network allowlist and public IP from host.env and refuses a
bad one (R797).

Run from services/:
    python -m unittest host_agent.tests.test_config_private_reach -v
"""

import dataclasses
import unittest
from unittest import mock

from credentials_core import private_reach
from host_agent import config
from host_agent.main import Agent
from host_agent.tests.test_agent import CFG, DOCKER, FakeClient

ENV = {'VARIC_URL': 'https://varic.example', 'VARIC_HOST_TOKEN': 't' * 8}


class TheWorkerReadsItsOwnList(unittest.TestCase):
    def test_a_host_name_entry_stops_the_worker_naming_the_entry(self):
        with self.assertRaises(config.Misconfigured) as caught:
            config.from_env({**ENV, 'VARIC_PRIVATE_ALLOW': '10.0.0.0/8 qa-db.corp'})
        self.assertIn("'qa-db.corp' is a host name", str(caught.exception))
        self.assertIn('host.env', str(caught.exception))

    def test_a_private_public_ip_stops_the_worker_naming_it(self):
        with self.assertRaises(config.Misconfigured) as caught:
            config.from_env({**ENV, 'VARIC_PUBLIC_IP': '192.168.1.4'})
        self.assertIn("'192.168.1.4' is not a public IP address", str(caught.exception))

    def test_the_report_carries_the_configured_public_ip(self):
        cfg = config.from_env({**ENV, 'VARIC_PUBLIC_IP': '93.184.216.34'})
        client = FakeClient()
        Agent(
            dataclasses.replace(CFG, public_ip=cfg.public_ip), client=client, runtime=DOCKER
        ).report()
        self.assertEqual(client.observed_payload['public_ip'], '93.184.216.34')

    def test_the_report_carries_the_lists_fingerprint(self):
        cfg = config.from_env({**ENV, 'VARIC_PRIVATE_ALLOW': '10.20.0.0/16'})
        client = FakeClient()
        Agent(dataclasses.replace(CFG, reach=cfg.reach), client=client, runtime=DOCKER).report()
        self.assertEqual(client.observed_payload['allow_digest'], cfg.reach.digest)
        self.assertNotEqual(cfg.reach.digest, '')

    def test_unset_is_the_empty_policy(self):
        self.assertIs(config.from_env(ENV).reach, private_reach.EMPTY)

    def test_a_list_is_loaded_with_this_machine_carved_out(self):
        with mock.patch.object(private_reach, 'discover', return_value=['10.20.0.9/32']):
            reach = config.from_env({**ENV, 'VARIC_PRIVATE_ALLOW': '10.20.0.0/16'}).reach
        self.assertIsNone(reach.refused('10.20.3.4'))
        self.assertEqual(reach.refused('10.20.0.9'), private_reach.NEVER)


if __name__ == '__main__':
    unittest.main()
