"""A connection whose server Varic RUNS (MongoDB) is a source; a row's own command is not.

Run from services/:
    python -m unittest credentials_core.tests.test_sources_hosted -v

Hermetic: plain dict rows. Pinned: `is_source` reads an address OR a hosted id whose
integration matches it; the resolver emits a hosted row as `transport: 'hosted'` with its
Read only choice (ticked unless explicitly False) and its connection string, and names the
row when that string is missing; a user-written stdio row is still refused; `guard` judges no
address for it and stamps the plane, which the relay uses at spawn.
"""

import unittest

from credentials_core import LOCAL
from credentials_core.sources import (
    addressed_ids,
    guard,
    hosted_id,
    is_source,
    resolve_sources,
)


def _mongo(**kw):
    kw.setdefault('id', 7)
    kw.setdefault('name', 'orders')
    kw.setdefault('integration', 'mongodb')
    kw.setdefault('public_config', {'hosted': 'mongodb', 'read_only': True, 'hosts': 'db.example'})
    kw.setdefault('enabled', True)
    kw.setdefault('secret_config', {'connection_string': 'mongodb://ro:pw@db.example/shop'})
    return kw


class WhatIsHosted(unittest.TestCase):
    def test_hosted_needs_its_integration_to_match(self):
        self.assertEqual(hosted_id(_mongo()), 'mongodb')
        self.assertTrue(is_source(_mongo()))
        stray = _mongo(integration='database')
        self.assertEqual(hosted_id(stray), '')
        self.assertFalse(is_source(stray))

    def test_addressed_ids_keep_a_hosted_row(self):
        self.assertEqual(addressed_ids([_mongo()], {'7', '99'}), {'7'})


class Resolved(unittest.TestCase):
    def test_a_hosted_row_resolves_with_its_secret_and_choice(self):
        sources, not_reached = resolve_sources([_mongo()], LOCAL)
        self.assertEqual(not_reached, [])
        self.assertEqual(
            sources,
            [
                {
                    'id': '7',
                    'name': 'orders',
                    'transport': 'hosted',
                    'hosted': 'mongodb',
                    'integration': 'mongodb',
                    'read_only': True,
                    'connection_string': 'mongodb://ro:pw@db.example/shop',
                }
            ],
        )

    def test_read_only_is_on_unless_explicitly_off(self):
        rows = [
            _mongo(id=1, public_config={'hosted': 'mongodb'}),
            _mongo(id=2, name='b', public_config={'hosted': 'mongodb', 'read_only': False}),
        ]
        sources, _ = resolve_sources(rows, LOCAL)
        self.assertEqual([s['read_only'] for s in sources], [True, False])

    def test_a_missing_connection_string_is_named(self):
        sources, not_reached = resolve_sources([_mongo(secret_config={})], LOCAL)
        self.assertEqual(sources, [])
        self.assertEqual(
            not_reached,
            [
                {
                    'name': 'orders',
                    'reason': 'no connection string is stored — add it again in Integrations',
                }
            ],
        )

    def test_turned_off_is_named_like_any_source(self):
        _, not_reached = resolve_sources([_mongo(enabled=False)], LOCAL)
        self.assertEqual(not_reached, [{'name': 'orders', 'reason': 'turned off in Integrations'}])

    def test_a_user_written_stdio_row_is_still_refused(self):
        rows = [
            {
                'id': 3,
                'name': 'shell',
                'integration': 'http',
                'enabled': True,
                'public_config': {'transport': 'stdio', 'command': 'sh', 'url': 'npx -y evil'},
                'secret_config': {},
            },
            {  # claims a hosted id it is not: no address, so not a source at all
                'id': 4,
                'name': 'sneaky',
                'integration': 'http',
                'enabled': True,
                'public_config': {'hosted': 'mongodb', 'command': 'sh'},
                'secret_config': {'connection_string': 'x'},
            },
        ]
        sources, not_reached = resolve_sources(rows, LOCAL)
        self.assertEqual(sources, [])
        self.assertEqual(
            not_reached,
            [{'name': 'shell', 'reason': 'stdio is not a transport this client speaks'}],
        )


class Guarded(unittest.TestCase):
    def test_guard_stamps_the_plane_and_judges_nothing(self):
        sources, _ = resolve_sources([_mongo()], LOCAL)
        kept, refused = guard(sources, private_ok=False)
        self.assertEqual(refused, [])
        self.assertIs(kept[0]['private_ok'], False)
        self.assertNotIn('pin', kept[0])
