"""The group-level questions about a project's connections, as pure dict work.

Run from services/:
    python -m unittest credentials_core.tests.test_conflict -v

Hermetic — no store, no DB, no plane. Both hosts call these two functions and neither may
re-derive them, for the same reason `preference_key` is shared: a plane that decided which
two rows a conflict is between, or what the survivor keeps, would be a second answer to a
question that has one.

The property worth the file is `was_effective`. R293 requires *"the record of what was
effective before the change survives on the connection"*, and adoption writes it on the LOSING
row — so the moment the user resolves in favour of the OTHER row, deleting the loser is
exactly when that record is destroyed. An implementation that only cleared the conflict flags
would pass every functional check and lose the answer to "which key was billing last week?"

`acting_row_id` is here too rather than beside `preference_key`, because it is the same KIND
of question — one asked of the whole group, not of a row — and because it exists for the same
reason this module does: a plane, or a UI, that worked out the answer for itself would be a
second precedence. It is the one place the id-order-is-creation-order assumption is written
down, which is what makes ordering the caller's query by NAME unable to change the answer.
"""

import unittest

from ..conflict import conflict_pair, survivor_public_config
from ..provenance import (
    ADOPTED_FROM,
    CONFLICT,
    CONFLICT_WINNER_ID,
    VALIDATED_AT,
    WAS_EFFECTIVE,
    acting_row_id,
)

_EFFECTIVE = {'workflows': 'connection', 'runs': 'credential'}


def _conflicted(winner_id):
    return {CONFLICT: True, CONFLICT_WINNER_ID: winner_id, WAS_EFFECTIVE: dict(_EFFECTIVE)}


class FindingTheTwoRows(unittest.TestCase):
    def test_the_marked_row_names_its_pair(self):
        rows = {7: {}, 8: _conflicted(7)}
        self.assertEqual(set(conflict_pair(rows, 8)), {7, 8})

    def test_the_winner_resolves_the_same_conflict(self):
        """The card may be opened from either side. The winner carries no record at all, so
        an implementation that only read `conn_id`'s own config would 404 half the time."""
        rows = {7: {}, 8: _conflicted(7)}
        self.assertEqual(set(conflict_pair(rows, 7)), {7, 8})

    def test_an_unconflicted_row_has_no_pair(self):
        self.assertIsNone(conflict_pair({7: {}, 8: {}}, 7))

    def test_a_row_outside_the_set_has_no_pair(self):
        # The caller scopes `rows` to one project+integration, so this IS the tenant check:
        # another project's id must find nothing rather than reach across.
        self.assertIsNone(conflict_pair({7: {}, 8: _conflicted(7)}, 99))

    def test_a_dangling_winner_is_no_conflict(self):
        # The recorded winner was deleted on another screen. There is nothing left to choose
        # between, and inventing a second party would delete a row nobody picked.
        self.assertIsNone(conflict_pair({8: _conflicted(7)}, 8))


class WhatTheSurvivorKeeps(unittest.TestCase):
    def test_was_effective_is_carried_off_the_row_being_deleted(self):
        """THE assertion. `was_effective` lives on the loser; deleting is when it is lost."""
        out = survivor_public_config({VALIDATED_AT: 'then'}, _conflicted(7))
        self.assertEqual(out[WAS_EFFECTIVE], _EFFECTIVE)

    def test_the_conflict_record_is_cleared(self):
        out = survivor_public_config(_conflicted(7), {})
        self.assertNotIn(CONFLICT, out)
        self.assertNotIn(CONFLICT_WINNER_ID, out)

    def test_the_survivors_own_record_is_never_overwritten(self):
        mine = {WAS_EFFECTIVE: {'runs': 'connection'}}
        out = survivor_public_config(mine, _conflicted(7))
        self.assertEqual(out[WAS_EFFECTIVE], {'runs': 'connection'})

    def test_everything_else_survives(self):
        out = survivor_public_config({VALIDATED_AT: 'then', 'repo': 'acme/app'}, {})
        self.assertEqual(out[VALIDATED_AT], 'then')
        self.assertEqual(out['repo'], 'acme/app')

    def test_the_inputs_are_not_mutated(self):
        # Both callers save the survivor and then DELETE the loser; a function that edited
        # its arguments in place would make that order load-bearing for the wrong reason.
        survivor, loser = _conflicted(7), _conflicted(9)
        survivor_public_config(survivor, loser)
        self.assertIs(survivor[CONFLICT], True)
        self.assertIn(WAS_EFFECTIVE, loser)


if __name__ == '__main__':
    unittest.main()


class WhichRowActs(unittest.TestCase):
    def test_no_rows_no_answer(self):
        self.assertIsNone(acting_row_id({}))

    def test_the_only_row_acts(self):
        self.assertEqual(acting_row_id({4: {}}), 4)

    def test_the_oldest_acts_between_two_the_user_made(self):
        # Id order IS creation order on both planes, and this function sorts by it rather
        # than trusting the caller — which is what makes a caller's `ORDER BY name` harmless
        # instead of a silent credential change.
        self.assertEqual(acting_row_id({9: {}, 3: {}}), 3)

    def test_a_row_the_user_made_beats_an_older_adopted_row(self):
        self.assertEqual(acting_row_id({1: {ADOPTED_FROM: 'x'}, 2: {}}), 2)

    def test_the_recorded_winner_outranks_everything(self):
        rows = {1: {ADOPTED_FROM: 'x'}, 2: _conflicted(1)}
        self.assertEqual(acting_row_id(rows), 1)

    def test_the_input_order_cannot_change_the_answer(self):
        rows = {9: {}, 3: {}}
        self.assertEqual(acting_row_id(rows), acting_row_id(dict(reversed(list(rows.items())))))
