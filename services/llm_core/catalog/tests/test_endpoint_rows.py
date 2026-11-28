"""The shared row builder — the half of "your server" both planes now answer with.

It was the orchestrator's private helper for six commits, and a cloud project that
connected a server got a picker with none of its models in it. These pin what BOTH
callers depend on, so a change made for one plane cannot quietly cost the other:

  * the row SHAPE, field for field — the cloud's `ModelCatalogEntryOut` is constructed
    from these keys directly, so a renamed key is a 500 on the harness list;
  * the three-way collapse — no names, empty names, and an ABSENT embedding annotation
    must all answer the same way, because those are the same user (nothing connected, a
    keyless box that lists nothing, a store written before the probe classified);
  * positive evidence only — a model is refused a capability unless the server named it.

Run from services/:
    python3 -m pytest llm_core/catalog/tests/test_endpoint_rows.py -q
"""

import unittest
from unittest import mock

from .. import model_catalog_gen as catalog
from ..endpoint_rows import EMBEDDING, IMAGES, THINKS, UNTESTED, rows_from

SERVED = ['qwen2.5-coder:7b', 'qwen3:8b']
EMBEDDER = 'nomic-embed-text:latest'


class TheRowShape(unittest.TestCase):
    def test_one_row_per_served_name_in_the_reserved_namespace(self):
        rows = rows_from(SERVED)
        self.assertEqual([r['id'] for r in rows], [f'{catalog.ENDPOINT_PREFIX}{m}' for m in SERVED])
        self.assertEqual([r['name'] for r in rows], SERVED)

    def test_the_id_routes_to_its_own_dialect_and_vendor(self):
        """Routing by SHAPE is what makes a row safe on a surface that never saw the
        overlay — including the cloud, whose chat gate reads `dialect_for` and nothing
        else about these ids."""
        for row in rows_from(SERVED):
            self.assertEqual(catalog.dialect_for(row['id']), catalog.ENDPOINT_PROVIDER)
            self.assertEqual(catalog.provider_for(row['id']), catalog.ENDPOINT_PROVIDER)
            self.assertEqual(row['provider'], row['runtime'])

    def test_the_keys_are_exactly_the_catalog_row_keys_both_planes_read(self):
        """THE CLOUD BUILDS ITS RESPONSE SCHEMA FROM THESE KEYS BY NAME, so the set is
        asserted rather than left to a reviewer's eye.

        AND THE FAILURE IT CATCHES IS SILENT, NOT LOUD — which is the reason to pin it
        rather than trust the schema to object. `ModelCatalogEntryOut` is a ninja Schema
        with pydantic's default `extra='ignore'` and a default on every field but `id`
        and `name`: an added key is DROPPED without complaint, a removed one silently
        takes its default, and a rename is both at once. Nothing raises. So a drift here
        does not break a tab — it ships rows quietly claiming defaults nobody chose,
        which is worse, and only this assertion would notice.

        THIS DIRECTION ONLY. A field added to the SCHEMA, with `rows_from` not updated,
        is the mirror gap and cannot be seen from inside llm_core (which must not import
        Django — test_llm_core_purity). Its twin lives in the backend suite:
        `devtools.tests.test_endpoint_catalog_overlay` derives the expected set from
        `ModelCatalogEntryOut.model_fields`."""
        self.assertEqual(
            set(rows_from(['m'])[0]),
            {
                'id',
                'name',
                'provider',
                'runtime',
                'capabilities',
                'reasoning_levels',
                'context_window',
                'default_reasoning_level',
                'aliases',
                'tier',
                'source',
            },
        )
        self.assertEqual(rows_from(['m'])[0]['source'], '', 'this computer’s own, unless told')
        self.assertEqual(rows_from(['m'], source='team')[0]['source'], 'team')

    def test_every_unasked_field_is_empty_rather_than_guessed(self):
        """A guessed capability is a promise the box never made — the picker paints
        affordances off these lists. `images` is the one the WIRE makes (below)."""
        for row in rows_from(SERVED):
            self.assertEqual(row['capabilities'], [IMAGES])
            self.assertEqual(row['reasoning_levels'], [])
            self.assertEqual(row['default_reasoning_level'], '')
            self.assertEqual(row['context_window'], 0)
            self.assertEqual(row['tier'], '')
            self.assertEqual(row['aliases'], [])


class UnknownIsSelectable(unittest.TestCase):
    """The three-way collapse the overlay's honesty rests on."""

    def test_nothing_connected_empty_and_blank_names_all_answer_the_same(self):
        self.assertEqual(rows_from([]), [])
        self.assertEqual(rows_from(None), [])
        self.assertEqual(rows_from(['', '  ']), [])

    def test_an_absent_annotation_and_an_empty_one_are_one_answer(self):
        """A store written before the connect probe classified anything omits the list
        entirely; a box that answers no capability route stores an empty one. Both mean
        "the server said nothing", and both must leave every model selectable."""
        self.assertEqual(rows_from([*SERVED, EMBEDDER]), rows_from([*SERVED, EMBEDDER], []))
        self.assertEqual(rows_from([*SERVED, EMBEDDER], None), rows_from([*SERVED, EMBEDDER], []))
        for row in rows_from([*SERVED, EMBEDDER]):
            self.assertEqual(row['capabilities'], [IMAGES])

    def test_only_a_name_the_server_classified_carries_the_embedding_flag(self):
        by_name = {r['name']: r['capabilities'] for r in rows_from([*SERVED, EMBEDDER], [EMBEDDER])}
        self.assertEqual(by_name[EMBEDDER], [EMBEDDING])
        self.assertEqual([by_name[m] for m in SERVED], [[IMAGES], [IMAGES]])

    def test_images_ride_because_the_registry_says_this_wire_carries_them(self):
        """D13: the registry declares `images` for the user's-server provider and local
        chat forwards image blocks, yet the rows said [] — and the composer read that as
        "X can't read images". The flag is the registry's, read live, never restated."""
        from llm_core.providers import registry

        self.assertIn(IMAGES, registry.REGISTRY['endpoint'].capabilities)
        self.assertEqual(rows_from(['m'])[0]['capabilities'], [IMAGES])
        with mock.patch.dict(
            registry.REGISTRY,
            {'endpoint': registry.REGISTRY['endpoint']._replace(capabilities=frozenset())},
        ):
            self.assertEqual(rows_from(['m'])[0]['capabilities'], [])

    def test_an_annotated_name_the_server_no_longer_lists_adds_no_row(self):
        """The two lists can drift — a model pulled between a connect and a read — and
        the served list is the one that decides what exists."""
        self.assertEqual([r['name'] for r in rows_from(SERVED, [EMBEDDER])], SERVED)


class AModelThatHasNotPassedTestServer(unittest.TestCase):
    def test_is_listed_and_marked_untested_and_the_rest_are_not(self):
        rows = {r['name']: r['capabilities'] for r in rows_from(['a', 'b'], [], ['b'])}
        self.assertEqual(rows['b'], [UNTESTED])
        self.assertNotIn(UNTESTED, rows['a'])

    def test_an_embedder_stays_an_embedder(self):
        self.assertEqual(rows_from(['e'], ['e'], ['e'])[0]['capabilities'], [EMBEDDING])


class AModelTestServerSawThink(unittest.TestCase):
    def test_carries_the_thinks_capability_and_its_ladder_stays_empty(self):
        rows = {r['name']: r for r in rows_from(['a', 'b'], thinking_ids=['a'])}
        self.assertEqual(rows['a']['capabilities'], [IMAGES, THINKS])
        self.assertEqual(rows['b']['capabilities'], [IMAGES])
        self.assertEqual(rows['a']['reasoning_levels'], [], 'AI Chat and workflows are unchanged')

    def test_carries_the_window_test_server_measured_and_0_when_none(self):
        rows = {r['name']: r for r in rows_from(['a', 'b'], windows={'a': 32768})}
        self.assertEqual((rows['a']['context_window'], rows['b']['context_window']), (32768, 0))

    def test_an_untested_one_is_only_untested(self):
        self.assertEqual(
            rows_from(['a'], [], ['a'], thinking_ids=['a'])[0]['capabilities'], [UNTESTED]
        )


if __name__ == '__main__':
    unittest.main()
