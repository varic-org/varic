"""What "use the project's sources" resolves to — the policy both planes share (D5).

Run from services/:
    python -m unittest credentials_core.tests.test_sources -v

Hermetic: plain dict rows, no store, no dial. Three things are pinned:

  1. WHAT COUNTS AS A SOURCE — a connection that carries an address. The Slack workspace
     and the GitHub account are connections for a different job, not failed sources.
  2. A SOURCE THAT IS NOT OFFERED IS NAMED, WITH A REASON. `enabled` bites here; so does
     a state outside `USABLE`; so does a transport the client cannot speak.
  3. THE HEADER MAP IS FORWARDED WHOLE, VERBATIM (R329). Sentry's hosted server wants
     `Authorization: Sentry-Bearer <token>`, which the old one-Bearer resolver refused
     outright. Nothing here rewrites, filters or judges a value.
"""

import json
import unittest

from credentials_core import GITHUB, LOCAL
from credentials_core.sources import (
    DIALABLE,
    SOURCES_SELECTED,
    resolve_sources,
    selected_ids,
    stored_headers,
)


def _row(**kw):
    kw.setdefault('id', 1)
    kw.setdefault('name', 'logs')
    kw.setdefault('integration', 'http')
    kw.setdefault('public_config', {'transport': 'http', 'url': 'https://logs.example/mcp'})
    kw.setdefault('enabled', True)
    kw.setdefault('secret_config', {})
    return kw


class WhatCountsAsASource(unittest.TestCase):
    def test_a_connection_with_an_address_is_a_source(self):
        sources, not_reached = resolve_sources([_row()], LOCAL)
        self.assertEqual([s['name'] for s in sources], ['logs'])
        self.assertEqual(sources[0]['url'], 'https://logs.example/mcp')
        self.assertEqual(sources[0]['id'], '1')
        self.assertEqual(not_reached, [])

    def test_the_preset_a_row_was_saved_from_rides_along_and_a_plain_row_has_none(self):
        # The runtime adds that preset's `guide` to the server's line (`source_line`).
        cfg = {'transport': 'http', 'url': 'http://10.0.0.5:3140/mcp', 'preset': 'cubeapm'}
        sources, _ = resolve_sources([_row(public_config=cfg)], LOCAL)
        self.assertEqual(sources[0]['preset'], 'cubeapm')
        self.assertNotIn('preset', resolve_sources([_row()], LOCAL)[0][0])

    def test_a_connection_with_no_address_is_not_a_source_and_not_a_failure(self):
        rows = [
            _row(integration='slack', name='acme workspace', public_config={'team_id': 'T1'}),
            _row(integration=GITHUB, name='GitHub', public_config={}),
        ]
        self.assertEqual(resolve_sources(rows, LOCAL), ([], []))

    def test_a_turned_off_source_is_named_with_its_reason(self):
        sources, not_reached = resolve_sources([_row(enabled=False)], LOCAL)
        self.assertEqual(sources, [])
        self.assertEqual(not_reached, [{'name': 'logs', 'reason': 'turned off in Integrations'}])

    def test_a_source_outside_USABLE_is_named_with_its_state(self):
        row = _row(
            public_config={
                'transport': 'http',
                'url': 'https://logs.example/mcp',
                'grant_expired': True,
            }
        )
        sources, not_reached = resolve_sources([row], LOCAL)
        self.assertEqual(sources, [])
        self.assertEqual(not_reached[0]['name'], 'logs')
        self.assertIn('expired', not_reached[0]['reason'])

    def test_a_transport_the_client_cannot_speak_is_named_rather_than_dropped(self):
        row = _row(name='mongo', public_config={'transport': 'stdio', 'url': 'mongodb-mcp'})
        sources, not_reached = resolve_sources([row], LOCAL)
        self.assertEqual(sources, [])
        self.assertIn('stdio', not_reached[0]['reason'])

    def test_only_url_transports_are_dialable(self):
        self.assertEqual(set(DIALABLE), {'http', 'sse'})

    def test_a_missing_transport_reads_as_http(self):
        row = _row(public_config={'url': 'https://logs.example/mcp'})
        self.assertEqual(resolve_sources([row], LOCAL)[0][0]['transport'], 'http')

    def test_the_order_is_the_rows_order(self):
        rows = [_row(id=i, name=n) for i, n in enumerate(('c', 'a', 'b'))]
        self.assertEqual([s['name'] for s in resolve_sources(rows, LOCAL)[0]], ['c', 'a', 'b'])


class TwoRowsWithOneName(unittest.TestCase):
    def test_the_second_is_suffixed_with_its_id_so_the_report_can_tell_them_apart(self):
        rows = [_row(id=1, name='logs'), _row(id=2, name='logs'), _row(id=3, name='logs')]
        sources, _ = resolve_sources(rows, LOCAL)
        self.assertEqual([s['name'] for s in sources], ['logs', 'logs#2', 'logs#3'])

    def test_a_skipped_twin_is_named_by_the_same_rule(self):
        rows = [_row(id=1, name='logs'), _row(id=2, name='logs', enabled=False)]
        sources, not_reached = resolve_sources(rows, LOCAL)
        self.assertEqual([s['name'] for s in sources], ['logs'])
        self.assertEqual(not_reached[0]['name'], 'logs#2')


class TheStoredMap(unittest.TestCase):
    def test_the_stored_map_is_double_decoded(self):
        """`secret_config` is decrypted JSON and the form stores the map as a JSON STRING
        inside it. One decode returns a string, which iterates as characters."""
        got = stored_headers({'headers': json.dumps({'Authorization': 'Bearer sk-live'})})
        self.assertEqual(got, {'Authorization': 'Bearer sk-live'})

    def test_an_already_decoded_map_is_tolerated(self):
        self.assertEqual(stored_headers({'headers': {'X-Api-Key': 'k'}}), {'X-Api-Key': 'k'})

    def test_no_headers_reads_as_no_headers(self):
        self.assertEqual(stored_headers({}), {})
        self.assertEqual(stored_headers(None), {})

    def test_an_undecodable_secret_is_no_headers_not_a_crash(self):
        self.assertEqual(stored_headers({'headers': 'not json at all'}), {})
        self.assertEqual(stored_headers({'headers': '[1, 2]'}), {})


class TheHeaderMapIsForwardedWhole(unittest.TestCase):
    def _sources(self, headers):
        row = _row(secret_config={'headers': json.dumps(headers)} if headers is not None else {})
        return resolve_sources([row], LOCAL)

    def test_a_non_bearer_authorization_value_is_forwarded_verbatim(self):
        """R329. The row the connector could never dial: Sentry's hosted server."""
        sources, not_reached = self._sources({'Authorization': 'Sentry-Bearer xyz'})
        self.assertEqual(not_reached, [])
        self.assertEqual(
            sources[0]['auth'],
            {'mode': 'headers', 'headers': {'Authorization': 'Sentry-Bearer xyz'}},
        )

    def test_every_header_travels_not_just_authorization(self):
        headers = {'Authorization': 'Bearer x', 'X-Tenant': 'acme', 'X-Api-Key': 'y'}
        sources, not_reached = self._sources(headers)
        self.assertEqual(not_reached, [])
        self.assertEqual(sources[0]['auth']['headers'], headers)

    def test_a_value_is_never_rewritten_inside(self):
        """Inner whitespace is the value's own; only the surrounding kind is stripped
        (see the test below) — nothing here re-encodes a scheme or a token."""
        sources, _ = self._sources({'Authorization': 'Basic  YWJj'})
        self.assertEqual(sources[0]['auth']['headers']['Authorization'], 'Basic  YWJj')

    def test_an_open_server_carries_an_empty_map_not_an_empty_authorization(self):
        sources, _ = self._sources(None)
        self.assertEqual(sources[0]['auth'], {'mode': 'headers', 'headers': {}})

    def test_a_blank_header_name_is_dropped_rather_than_sent(self):
        sources, _ = self._sources({'': 'x', ' X-Api-Key ': 'k'})
        self.assertEqual(sources[0]['auth']['headers'], {'X-Api-Key': 'k'})

    def test_a_control_character_in_a_header_names_the_row_not_the_wire(self):
        """A CR/LF INSIDE a stored value makes httpx refuse the request, which the run
        would report as "connection closed" — a server blamed for a form paste."""
        sources, not_reached = self._sources({'X-Api-Key': 'k\r\nX-Evil: 1'})
        self.assertEqual(sources, [])
        self.assertEqual(
            not_reached,
            [{'name': 'logs', 'reason': 'header X-Api-Key contains a control character'}],
        )
        sources, not_reached = self._sources({'X-Api\x00Key': 'k'})
        self.assertEqual(sources, [])
        self.assertIn('control character', not_reached[0]['reason'])

    def test_surrounding_whitespace_on_a_value_is_stripped_not_refused(self):
        """A paste with a trailing newline dialled yesterday (the connector's
        `bearer_token` stripped it); refusing it today would turn a working row into a
        `not_reached` line over a character nobody can see. Stripped, then checked."""
        sources, not_reached = self._sources({'Authorization': ' Sentry-Bearer t\n'})
        self.assertEqual(not_reached, [])
        self.assertEqual(sources[0]['auth']['headers'], {'Authorization': 'Sentry-Bearer t'})

    def test_a_row_with_headers_is_never_offered_without_them(self):
        """No path resolves a row to a source and leaves the map behind."""
        sources, _ = self._sources({'X-Api-Key': 'k'})
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0]['auth']['headers'], {'X-Api-Key': 'k'})


class WhichSourcesANodeNamed(unittest.TestCase):
    """`selected_ids`: the node's own restriction, read once for both planes. Absent and
    garbled read as ALL — a typo in a config blob must not fail a run (the same
    tolerance `caps()` shows a garbled cap); an empty list is "only these: none"."""

    def test_the_key_is_spelled_the_way_the_form_writes_it(self):
        self.assertEqual(SOURCES_SELECTED, 'sources_selected')

    def test_absent_none_blank_and_garbage_read_as_all(self):
        for cfg in ({}, None, {SOURCES_SELECTED: None}, {SOURCES_SELECTED: ''}):
            self.assertIsNone(selected_ids(cfg), cfg)
        for raw in ('not json', '{"a": 1}', '12', 12, {'a': 1}, True):
            self.assertIsNone(selected_ids({SOURCES_SELECTED: raw}), raw)

    def test_a_json_string_of_ids_reads_as_the_set_of_their_strings(self):
        self.assertEqual(selected_ids({SOURCES_SELECTED: '[12,7]'}), {'12', '7'})

    def test_a_real_list_reads_the_same_way(self):
        self.assertEqual(selected_ids({SOURCES_SELECTED: [12, 7]}), {'12', '7'})

    def test_numeric_items_are_normalised_and_string_items_stripped(self):
        got = selected_ids({SOURCES_SELECTED: [12, 7.0, ' 3 ', '', '  ', True, False, None]})
        self.assertEqual(got, {'12', '7', '3'})

    def test_an_empty_list_means_nothing_is_offered(self):
        self.assertEqual(selected_ids({SOURCES_SELECTED: '[]'}), set())
        self.assertEqual(selected_ids({SOURCES_SELECTED: []}), set())

    def test_a_non_integral_float_names_nobody_and_is_dropped(self):
        """`7.5` is not an id anyone ticked; coercing it to `'7'` would make the engine
        ask a connection the human never named while the picker drops the item."""
        self.assertEqual(selected_ids({SOURCES_SELECTED: '[7.5]'}), set())
        self.assertEqual(selected_ids({SOURCES_SELECTED: '[7.0]'}), {'7'})
        self.assertEqual(selected_ids({SOURCES_SELECTED: '[7.5, 3]'}), {'3'})

    def test_a_non_finite_number_is_dropped_not_a_crash(self):
        """`json.loads` accepts NaN, Infinity and 1e400, and `int()` of any of them
        raises — a typo in a config blob must not fail a run."""
        for raw in ('[NaN]', '[Infinity]', '[1e400]'):
            self.assertEqual(selected_ids({SOURCES_SELECTED: raw}), set(), raw)
        self.assertEqual(selected_ids({SOURCES_SELECTED: '[NaN, 7]'}), {'7'})


class OnlyTheSourcesANodeNamed(unittest.TestCase):
    """`resolve_sources(..., selected=...)`. A deselected row is neither offered nor
    reported — `with_facts` clamps confidence and `brief()` tells the model to write "not
    checked" for anything in `not_reached`, and a deliberate choice is not a gap. A
    selected id that matches no row IS a gap (R330): it could not be asked, and it is
    what makes a definition copied between projects honest instead of silently source-less.
    """

    def _rows(self):
        return [_row(id=1, name='sentry'), _row(id=2, name='logs')]

    def test_none_is_byte_identical_to_the_unfiltered_answer(self):
        rows = [_row(id=1, name='sentry'), _row(id=2, name='logs', enabled=False)]
        self.assertEqual(resolve_sources(rows, LOCAL, None), resolve_sources(rows, LOCAL))

    def test_only_the_chosen_rows_are_offered(self):
        sources, not_reached = resolve_sources(self._rows(), LOCAL, selected={'2'})
        self.assertEqual([s['name'] for s in sources], ['logs'])
        self.assertEqual(not_reached, [])

    def test_a_deselected_row_is_in_neither_list(self):
        sources, not_reached = resolve_sources(self._rows(), LOCAL, selected={'1'})
        self.assertEqual([s['name'] for s in sources], ['sentry'])
        self.assertEqual(not_reached, [])

    def test_a_deselected_row_that_is_also_turned_off_is_not_reported_either(self):
        rows = [_row(id=1, name='sentry'), _row(id=2, name='logs', enabled=False)]
        sources, not_reached = resolve_sources(rows, LOCAL, selected={'1'})
        self.assertEqual([s['name'] for s in sources], ['sentry'])
        self.assertEqual(not_reached, [])

    def test_a_selected_row_turned_off_in_integrations_is_still_named_as_such(self):
        rows = [_row(id=1, name='sentry'), _row(id=2, name='logs', enabled=False)]
        sources, not_reached = resolve_sources(rows, LOCAL, selected={'2'})
        self.assertEqual(sources, [])
        self.assertEqual(not_reached, [{'name': 'logs', 'reason': 'turned off in Integrations'}])

    def test_a_selected_id_with_no_row_is_named_as_removed(self):
        sources, not_reached = resolve_sources(self._rows(), LOCAL, selected={'1', '99'})
        self.assertEqual([s['name'] for s in sources], ['sentry'])
        self.assertEqual(
            not_reached, [{'name': 'source #99', 'reason': 'not a connection of this project'}]
        )

    def test_removed_ids_are_reported_in_id_order(self):
        _s, not_reached = resolve_sources([], LOCAL, selected={'30', '4', '100'})
        self.assertEqual(
            [u['name'] for u in not_reached], ['source #4', 'source #30', 'source #100']
        )

    def test_a_superscript_digit_in_a_selection_is_reported_not_a_crash(self):
        """`'²'.isdigit()` is True and `int('²')` raises; the id order must not trust it."""
        _s, not_reached = resolve_sources([], LOCAL, selected={'²', '3'})
        self.assertEqual([u['name'] for u in not_reached], ['source #3', 'source #²'])

    def test_an_empty_selection_offers_nothing_and_reports_nothing(self):
        self.assertEqual(resolve_sources(self._rows(), LOCAL, selected=set()), ([], []))

    def test_the_dedupe_suffix_does_not_move_when_a_namesake_is_deselected(self):
        """Names are deduped over every url-bearing row BEFORE the selection applies, so
        the run keeps calling the second `logs` `logs#2` whether or not the first is on."""
        rows = [_row(id=1, name='logs'), _row(id=2, name='logs')]
        sources, _ = resolve_sources(rows, LOCAL, selected={'2'})
        self.assertEqual([s['name'] for s in sources], ['logs#2'])


if __name__ == '__main__':
    unittest.main()
