"""The ENVELOPE's own contract: which version, and what shape `entries` is in.

Split out of `test_extension_ingest.py` at the 500-line ceiling. Those tests drive what one
packet MEANS (modes, routes, refs, caps); these drive the wire contract around it — the
version floor that keeps old unpacked-zip installs working, and envelope 2's promise that
`entries` is the live set by construction rather than by every reader remembering to filter.

Run from services/:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_envelope
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from django.test import TestCase

from devtools.extension import ingest as extension_ingest

ORIGIN = 'https://app.customer.com'
BUILDS_URL = '/api/devtools/extension/builds/'


def packet(**over):
    """A minimal VALID packet, plus a pile of things this backend has never heard of."""
    base = {
        'schema': {'envelope': 1, 'client': '0.3.2'},
        'v': 1,
        'build_id': 'bld_01J8XW9K3M2Q7R',
        'idempotency_key': 'bld_01J8XW9K3M2Q7R',
        'site': {'origin': ORIGIN, 'branch': 'main'},
        'page': {'url': f'{ORIGIN}/settings/billing', 'path': '/settings/billing'},
        'targets': {'t_7': {'target_id': 't_7', 'selectors': {'css': 'div.plan-card'}}},
        'entries': [
            {'entry_id': 'e_1', 'mode': 'pick', 'targets': ['t_7'], 'intent': {'note': 'tighter'}}
        ],
    }
    base.update(over)
    return base


class SupersededArrayTests(TestCase):
    """Envelope 2: `entries` is the live set BY CONSTRUCTION.

    The replaced entry used to sit inline, so seven readers each had to filter it back out
    and the ingest's own docstring named the hazard — "an end that missed it would silently
    re-create the collapse". Parking them in their own array makes a reader that forgets
    still correct, without throwing the provenance away.
    """

    def _live(self, packet):
        from resolver_core.packet import parse_packet

        return [e.entry_id for e in parse_packet(packet).active_entries()]

    def test_envelope_2_entries_are_already_live(self):
        packet = {
            'schema': {'envelope': 2, 'client': '0.5.0'},
            'entries': [{'entry_id': 'e_2', 'mode': 'devtools_capture', 'supersedes': 'e_1'}],
            'superseded': [{'entry_id': 'e_1', 'mode': 'devtools_capture'}],
            'targets': {},
        }
        # The filter finds nothing to REMOVE, which is the identity it should now be. Note
        # the id set is NOT empty — the live entry still carries its supersedes ref — it
        # simply names nothing present. Asserting the set were empty would pin a claim the
        # code does not make.
        self.assertEqual(self._live(packet), ['e_2'])
        replaced = extension_ingest.superseded_ids(packet['entries'])
        kept = [e['entry_id'] for e in packet['entries'] if e['entry_id'] not in replaced]
        self.assertEqual(kept, ['e_2'])

    def test_envelope_1_inline_supersedes_still_filters(self):
        # Unpacked-zip installs with no auto-update keep sending this shape, and here the
        # filter is still load-bearing.
        entries = [
            {'entry_id': 'e_1', 'mode': 'devtools_capture'},
            {'entry_id': 'e_2', 'mode': 'devtools_capture', 'supersedes': 'e_1'},
        ]
        packet = {'schema': {'envelope': 1, 'client': '0.4.0'}, 'entries': entries, 'targets': {}}
        self.assertEqual(self._live(packet), ['e_2'])
        self.assertEqual(extension_ingest.superseded_ids(entries), {'e_1'})

    def test_the_superseded_array_is_a_known_envelope_key(self):
        # An unknown key is carried through with a warning; `superseded` must not earn one.
        self.assertIn('superseded', extension_ingest.KNOWN_ENVELOPE_KEYS)

    def test_an_envelope_2_packet_is_not_refused_as_from_the_future(self):
        self.assertGreaterEqual(extension_ingest.ENVELOPE_VERSION, 2)
        # The floor stays at 1 so envelope-1 installs keep working.
        self.assertEqual(extension_ingest.MIN_ENVELOPE_VERSION, 1)
