"""The rules the page says too, run on the one file both planes read (`shared_rules/`).

infra/scripts/backend_tests.sh devtools.tests.test_shared_rules
"""

import json
from pathlib import Path

from django.test import SimpleTestCase

from credentials_core import urlguard

from ..api.endpoint import _host_of

RULES = Path(__file__).parent.parent / 'shared_rules'


class SameServer(SimpleTestCase):
    def test_a_stored_host_and_a_typed_address_name_one_server_as_the_page_says(self):
        for stored, typed, same in json.loads((RULES / 'same_server.json').read_text())['pairs']:
            # The page compares against the host a read publishes, never the stored address.
            self.assertEqual(urlguard.same_server(_host_of(stored), typed), same, (stored, typed))
