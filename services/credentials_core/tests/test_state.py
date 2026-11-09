"""The one rule two readers used to answer differently.

Run from services/:
    python -m unittest credentials_core.tests.test_state -v

Hermetic: no store, no key, no network. `checkable` is asked only about pairs that have no
checker, so nothing here can reach a vendor.

What is pinned:

  1. AN UNSTAMPED ROW IS USABLE. The gate reads this predicate (R127 put it on the claim
     path), so a strict reading is not a warning — it is every run refused, silently, for
     every project whose credential nobody has asked about yet.
  2. A RECORDED REJECTION REFUSES, in both of the shapes `stamps()` can leave behind. This
     is the rung the gate and the screen used to part company on.
  3. `checkable` AND `validate` AGREE. `checkable` exists so a surface can decline to offer a
     button that would 400; if it ever said yes where `validate` returns None, the button
     comes back and the honest state goes with it.
"""

import unittest

from .. import registry, state
from ..provenance import GRANT_EXPIRED, TOKEN_SCOPES, VALIDATED_AT, VALIDATION_ERROR
from ..validate import _CHECKER, Verdict, checkable, stamps, validate

_NOW = '2026-09-08T12:00:00+00:00'


class SilenceIsNotARefusal(unittest.TestCase):
    def test_a_row_with_no_stamps_is_unchecked_and_usable(self):
        self.assertEqual(state.record_state({}), state.UNCHECKED)
        self.assertTrue(state.usable(state.record_state({})))

    def test_a_row_that_cannot_be_checked_is_stored_and_still_usable(self):
        # The ~20 catalog integrations with no vendor check on this plane. They are NOT
        # "not checked yet": that promises a check that will never arrive, which is a
        # permanent amber warning beside a button that can only fail.
        self.assertEqual(state.record_state({}, can_check=False), state.STORED)
        self.assertTrue(state.usable(state.record_state({}, can_check=False)))

    def test_public_config_may_be_absent_entirely(self):
        self.assertEqual(state.record_state(None), state.UNCHECKED)


class ARecordedRejectionRefuses(unittest.TestCase):
    def test_a_failed_verdict_is_invalid_in_the_shape_stamps_writes_it(self):
        stamped = stamps(Verdict(False, (), 'GitHub rejected the token.'), _NOW)
        self.assertEqual(state.record_state(stamped), state.INVALID)
        self.assertFalse(state.usable(state.record_state(stamped)))

    def test_a_null_timestamp_with_no_message_is_still_a_rejection(self):
        # THE RUNG THE TWO READERS PARTED ON. The gate treated it as a carried-over failure;
        # the screen treated it as silence and drew "Not checked yet". A reader that
        # downgrades a recorded failure to "nobody asked" is the one that spends a dead
        # credential, so the gate's reading is the one that survived.
        self.assertEqual(state.record_state({VALIDATED_AT: None}), state.INVALID)
        self.assertEqual(state.record_state({VALIDATED_AT: None}, can_check=False), state.INVALID)

    def test_an_error_beats_a_stale_success_timestamp(self):
        # `stamps()` writes both keys together, so a row carrying an error AND a timestamp is
        # one whose validation failed after an earlier success. Reading the timestamp first
        # would report a rejected credential as working.
        cfg = {VALIDATED_AT: _NOW, VALIDATION_ERROR: 'Anthropic rejected the API key.'}
        self.assertEqual(state.record_state(cfg), state.INVALID)

    def test_a_blank_error_is_not_an_error(self):
        # What a SUCCESS looks like: `stamps()` clears the message rather than dropping it.
        ok = stamps(Verdict(True, ('repo',), ''), _NOW)
        self.assertEqual(ok[VALIDATION_ERROR], '')
        self.assertEqual(ok[TOKEN_SCOPES], ['repo'])
        self.assertEqual(state.record_state(ok), state.VALID)
        self.assertTrue(state.usable(state.record_state(ok)))


class UsableIsTheOnlyGate(unittest.TestCase):
    def test_every_state_but_a_rejection_or_an_ended_grant_may_run(self):
        self.assertEqual(
            {
                s
                for s in (
                    state.VALID,
                    state.UNCHECKED,
                    state.STORED,
                    state.INVALID,
                    state.EXPIRED,
                )
                if state.usable(s)
            },
            set(state.USABLE),
        )

    def test_an_EXPIRED_GRANT_REFUSES_THE_RUN(self):
        """The one change in this release with production blast radius, pinned on its own.

        `USABLE` is R127's claim-gate predicate. An expired grant cannot push, so a run must
        refuse on it with a message naming the connection rather than fail halfway through on
        whatever the vendor returns. Adding `EXPIRED` to `USABLE` would look like a tidy-up
        and would be the whole feature going quietly backwards."""
        self.assertNotIn(state.EXPIRED, state.USABLE)
        self.assertFalse(state.usable(state.EXPIRED))

    def test_a_state_this_module_has_never_heard_of_refuses(self):
        # A reader that has drifted asks about a state that does not exist here. False is the
        # safe direction for a question whose True branch spends money.
        self.assertFalse(state.usable('probably-fine'))
        self.assertFalse(state.usable(None))


class AnEndedGrantIsNotARejection(unittest.TestCase):
    """Two failures, two remedies, and a state is what a screen can offer a button for."""

    def test_the_stamp_classifies_a_row_as_expired(self):
        self.assertEqual(
            state.record_state({GRANT_EXPIRED: True, VALIDATION_ERROR: 'gone'}),
            state.EXPIRED,
        )

    def test_it_outranks_the_error_message(self):
        """A rung ABOVE `invalid`, and the order is the point: an expired grant is also a
        failed validation, so `stamps()` writes an error beside the flag. Reading the error
        first would classify every expired grant as a plain rejection and put a form asking
        for a new secret in front of a user whose secret was never the problem."""
        stamped = stamps(Verdict(False, (), 'the grant expired', expired=True), _NOW)
        self.assertEqual(state.record_state(stamped), state.EXPIRED)

    def test_a_plain_rejection_is_still_INVALID(self):
        self.assertEqual(
            state.record_state(stamps(Verdict(False, (), 'HTTP 403'), _NOW)), state.INVALID
        )

    def test_reconnecting_clears_it(self):
        """`grant_expired` is always written, so a row that WAS expired and has since been
        re-validated stops saying so. A key only ever added would leave the screen telling a
        reconnected user to sign in again forever."""
        expired = stamps(Verdict(False, (), 'gone', expired=True), _NOW)
        self.assertEqual(state.record_state(expired), state.EXPIRED)
        fixed = {**expired, **stamps(Verdict(True, ('repo',), ''), _NOW)}
        self.assertEqual(state.record_state(fixed), state.VALID)


class CheckableMatchesValidate(unittest.TestCase):
    """`checkable(i, m)` is `validate(kind_for(i, m), …) is not None`, said cheaply."""

    def test_the_registry_integrations_report_what_validate_would_do(self):
        for integration in sorted(registry.INTEGRATIONS):
            for mode in (registry.LOCAL, registry.CLOUD):
                kind = registry.kind_for(integration, mode)
                claimed = checkable(integration, mode)
                if not claimed:
                    # Safe to actually call: no checker means it returns before any network.
                    self.assertIsNone(
                        validate(kind, 'irrelevant'),
                        f'{integration}/{mode}: checkable said no, validate would answer',
                    )
                else:
                    self.assertIn(kind, _CHECKER)

    def test_an_integration_with_no_registry_row_cannot_be_checked(self):
        # Most of the catalog: database, slack, sentry, snowflake, aws… They save fine and
        # there is nothing here to ask about them, which `STORED` is the honest word for.
        for integration in ('database', 'slack', 'sentry', 'aws'):
            self.assertFalse(checkable(integration, registry.CLOUD))
            self.assertIsNone(validate(registry.kind_for(integration, registry.CLOUD), 'x'))

    def test_the_claude_subscription_and_your_server_are_not_checkable_here(self):
        # Its bytes are sealed in the OS keychain and it is checked by driving the bundled
        # CLI, which has three verdicts — `unknown` cannot go into a two-state stamp.
        self.assertFalse(checkable(registry.ANTHROPIC, registry.LOCAL))
        # Your server is judged by Test server (`checks`), never by a vendor check.
        for mode in (registry.LOCAL, registry.CLOUD):
            self.assertFalse(checkable(registry.ENDPOINT, mode))
        self.assertTrue(checkable(registry.ANTHROPIC, registry.CLOUD))
        self.assertTrue(checkable(registry.GITHUB, registry.LOCAL))


class RowStateCallsCheckableOnce(unittest.TestCase):
    def test_it_pairs_the_stamps_with_the_plane(self):
        self.assertEqual(state.row_state({}, registry.GITHUB, registry.CLOUD), state.UNCHECKED)
        self.assertEqual(state.row_state({}, registry.ANTHROPIC, registry.LOCAL), state.STORED)
        self.assertEqual(state.row_state({}, 'snowflake', registry.CLOUD), state.STORED)
        # A stamp outranks checkability in both directions: a Slack row the OAuth callback
        # vouched for reads VALID even though nothing here could re-ask.
        self.assertEqual(
            state.row_state({VALIDATED_AT: _NOW}, 'slack', registry.CLOUD), state.VALID
        )


if __name__ == '__main__':
    unittest.main()
