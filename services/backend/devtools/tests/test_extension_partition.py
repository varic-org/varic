"""THE PARTITION: every mark the 202 reported ends in the LEDGER — exactly one row, in a
terminal-or-pending state, on the build's one envelope ticket.

A LOST MARK IS THE WORST FAILURE THIS PRODUCT HAS. The designer is told, on a 202, that
their mark was received; nothing is then done with it, no ledger row records it, no error
is raised anywhere, and the pull request does not mention it. From every surface a human
can reach it is indistinguishable from a mark that was carefully considered.

`test_a_mark_never_falls_between` survives the resolver's deletion IN SPIRIT
(EVIDENCE_THROUGH_PLAN §3: the invariant transfers to the ledger): where it used to
assert "ticketed or stamped SKIPPED", it now asserts one ledger row per reported mark,
each holding a state (`pending` at queue time; `placed` / `could_not_place` /
`no_outcome` once the run reports) and each stamped with the envelope ticket.

The NAMING family below is unchanged in what it defends: the ingest and the queue key
marks by `extension_ingest.entry_ref`, and every historical way the two ends disagreed
(nameless marks, numeric ids, ids shaped like positions, 64-char collisions, superseded
re-captures) is still a way to lose a mark if the keying regresses.

DB-GATED: Django TestCases needing Postgres.

Run:
    infra/scripts/backend_tests.sh devtools.tests.test_extension_partition
"""

import os

import django

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
django.setup()

from resolver_core import parse_packet

from devtools.extension import verdicts as extension_verdicts
from devtools.models import DevToolsTicket, ExtensionVerdict
from devtools.tests.test_extension_arc import ArcTestCase, entry, packet


def nameless(entry_id=None):
    """A mark whose `entry_id` the client did not send, or sent as something that is not a
    string. Both are open payload, and `resolver_core.packet.as_str` turns both into ''."""
    mark = entry('unused', ['t_1'])
    if entry_id is None:
        del mark['entry_id']
    else:
        mark['entry_id'] = entry_id
    return mark


class PartitionTestCase(ArcTestCase):
    def assertEveryReportedMarkWasHandled(self, build):
        """Counted, not matched: matching ids against rows would bake this module's own
        idea of how the two ends agree into its oracle — the assumption that failed."""
        reported = [rid for route in build.routes or [] for rid in route.get('entry_ids') or []]
        rows = list(ExtensionVerdict.objects.filter(build=build))
        handled = [
            r for r in rows if r.ticket_id and r.decision in extension_verdicts.LEDGER_STATES
        ]
        self.assertEqual(
            len(handled),
            len(reported),
            f'the 202 reported {len(reported)} mark(s); {len(handled)} hold a ledger state '
            f'on a ticket. Rows: {[(r.entry_id, r.decision, r.ticket_id) for r in rows]}',
        )
        if reported:
            self.assertTrue(
                DevToolsTicket.objects.filter(id=f'EXT-{build.build_id}').exists(),
                'the envelope ticket the ledger rows point at does not exist',
            )


class NoMarkFallsBetweenTests(PartitionTestCase):
    def test_a_mark_never_falls_between(self):
        """The ordinary mixed build: a pick and a region ink. Under the resolver one of
        these became code and one a skip; now BOTH ride the envelope — and the invariant
        is that both are in the ledger with a state. If this goes red the partition is
        broken for every packet, not just an awkward one."""
        body = packet(
            [entry('e_1', ['t_1']), entry('e_2', ['t_2', 't_3'], mode='region', intent={})],
            ['t_1', 't_2', 't_3'],
        )
        build = self.build_with(body)
        self.assertEveryReportedMarkWasHandled(build)

    def test_a_mark_with_no_entry_id_is_still_queued(self):
        """The two ends disagreed about the name once already: `split_routes` reported a
        positional ref while the parser coerced the missing id to ''. The queue now keys
        rows by `entry_ref` exactly as the ingest does, so a nameless mark still lands."""
        build = self.build_with(packet([nameless()], ['t_1']))
        self.assertEveryReportedMarkWasHandled(build)
        self.assertEqual(
            [r.entry_id for r in ExtensionVerdict.objects.filter(build=build)], ['e#0']
        )

    def test_a_numeric_entry_id_is_still_queued(self):
        """The same disagreement through the other door: `as_str` returns '' for an int
        just as it does for a missing key."""
        build = self.build_with(packet([nameless(7)], ['t_1']))
        self.assertEveryReportedMarkWasHandled(build)

    def test_two_nameless_marks_do_not_collapse_onto_one_row(self):
        """Two marks, neither named, must be two ledger rows — one key each. When they
        shared a key, one mark was ticketed twice and the other never got a decision at
        all. Seen on a live build, not derived."""
        body = packet([nameless(), nameless(7)], ['t_1'])
        build = self.build_with(body)
        self.assertEveryReportedMarkWasHandled(build)
        rows = list(ExtensionVerdict.objects.filter(build=build))
        self.assertEqual(
            {r.entry_id for r in rows},
            {'e#0', 'e#1'},
            'the ledger rows are not named the way the 202 named the marks',
        )

    def test_a_client_id_cannot_claim_a_position_that_is_not_its_own(self):
        """The positional fallback namespace is reserved: an id claiming a position it
        does not hold is declined the way a numeric id is."""
        body = packet([entry('e#1', ['t_1']), nameless()], ['t_1'])
        build = self.build_with(body)
        self.assertEveryReportedMarkWasHandled(build)
        self.assertEqual(
            {r.entry_id for r in ExtensionVerdict.objects.filter(build=build)},
            {'e#0', 'e#1'},
        )

    def test_two_long_ids_that_agree_for_64_characters_do_not_collapse(self):
        """`ExtensionVerdict.entry_id` is 64 wide and an over-long id is digested, not
        truncated — two ids that agree for their first 64 characters must stay two rows."""
        body = packet(
            [entry('e_' + 'x' * 70 + 'a', ['t_1']), entry('e_' + 'x' * 70 + 'b', ['t_2'])],
            ['t_1', 't_2'],
        )
        build = self.build_with(body)
        self.assertEveryReportedMarkWasHandled(build)
        rows = list(ExtensionVerdict.objects.filter(build=build))
        self.assertEqual(len(rows), 2)
        self.assertEqual(len({r.entry_id for r in rows}), 2, 'two marks under one name')

    def test_a_re_capture_does_not_promise_the_mark_it_replaced(self):
        """A superseded entry stays in `entries` as provenance and is excluded from the
        work. The 202 must report only the survivor, and the ledger must hold only the
        survivor — a row for the superseded one would be a promise nothing can keep."""
        first = entry('e_1', ['t_1'])
        again = entry('e_2', ['t_1'])
        again['supersedes'] = 'e_1'
        body = packet([first, again], ['t_1'])
        build = self.build_with(body)
        self.assertEveryReportedMarkWasHandled(build)
        self.assertEqual(
            [rid for route in build.routes for rid in route['entry_ids']],
            ['e_2'],
            'the 202 promised a mark the corpus will never account for',
        )
        self.assertEqual(
            [r.entry_id for r in ExtensionVerdict.objects.filter(build=build)], ['e_2']
        )

    def test_a_named_sibling_does_not_absorb_a_nameless_one(self):
        body = packet([entry('e_1', ['t_1']), nameless()], ['t_1', 't_2'])
        build = self.build_with(body)
        self.assertEveryReportedMarkWasHandled(build)
        self.assertEqual(ExtensionVerdict.objects.filter(build=build).count(), 2)

    def test_the_objective_names_every_reported_mark(self):
        """The other half of the partition: a mark in the ledger but absent from the
        objective is a mark the coding agent can never place — the drop moved one seam
        downstream. Every ledger key must appear as a trailer key in the envelope."""
        body = packet([entry('e_1', ['t_1']), nameless(), nameless(7)], ['t_1', 't_2'])
        build = self.build_with(body)
        what = DevToolsTicket.objects.get(id=f'EXT-{build.build_id}').what_to_do
        for row in ExtensionVerdict.objects.filter(build=build):
            self.assertIn(
                f'Varic-Mark: {row.entry_id}',
                what,
                f'mark {row.entry_id!r} is in the ledger but not in the objective',
            )


class ResultsCloseTheLoopTests(PartitionTestCase):
    """The invariant holds THROUGH the results too: settling outcomes can only ever move
    rows between ledger states — never below the count the 202 promised."""

    def test_results_never_shrink_the_ledger(self):
        body = packet([entry('e_1', ['t_1']), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        build = self.build_with(body)
        extension_verdicts.record_mark_results(
            build, [{'key': 'e_1', 'outcome': 'placed', 'sha': 'abc1234'}]
        )
        self.assertEveryReportedMarkWasHandled(build)
        states = {r.entry_id: r.decision for r in ExtensionVerdict.objects.filter(build=build)}
        self.assertEqual(states['e_1'], ExtensionVerdict.Decision.PLACED)
        self.assertEqual(states['e_2'], ExtensionVerdict.Decision.NO_OUTCOME)

    def test_a_result_for_a_mark_nobody_queued_cannot_invent_a_row(self):
        build = self.build_with(packet([entry('e_1', ['t_1'])], ['t_1']))
        out = extension_verdicts.record_mark_results(
            build, [{'key': 'e_ghost', 'outcome': 'placed', 'sha': 'abc'}]
        )
        self.assertEqual(out['ignored'], 1)
        self.assertEqual(ExtensionVerdict.objects.filter(build=build).count(), 1)
        self.assertEveryReportedMarkWasHandled(build)

    def test_the_packet_and_the_ledger_agree_after_a_round_trip(self):
        """`pairs_for`-style agreement without the resolver: every parsed active entry
        maps onto exactly one ledger row by ref."""
        from devtools.extension.ingest import entry_ref

        body = packet([nameless(), entry('e_2', ['t_2'])], ['t_1', 't_2'])
        build = self.build_with(body)
        parsed = parse_packet(build.packet)
        refs = [entry_ref(e.entry_id, i) for i, e in enumerate(parsed.entries)]
        rows = {r.entry_id for r in ExtensionVerdict.objects.filter(build=build)}
        self.assertEqual(set(refs), rows)
