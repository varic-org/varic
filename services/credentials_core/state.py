"""What a row's stamps MEAN — the one answer to "is this credential usable".

`provenance.py` owns the KEY NAMES a validation writes and `validate.py` owns what produces
their values. This module owns the third thing, which was the one nobody owned: how a reader
turns those keys back into a state, and which of those states a run may proceed on.

IT EXISTS BECAUSE TWO READERS DISAGREED ABOUT ONE ROW. Cloud's `_validation_state` read an
UNSTAMPED connection as valid and let the claim gate spend it, while the Integrations screen
read the same row as `unchecked` and painted a warning on it. Both were defensible alone; a
product in which the gate proceeds on a credential the user is being told is unverified is
the two-store defect arriving in the reader layer, which is what this whole phase deletes.
So the classification is written once, here, and both planes and the UI are served its answer
(`ConnectionRow.state`) rather than each deriving one.

**AN UNSTAMPED ROW IS USABLE, AND THAT IS THE DELIBERATE ANSWER.** Silence is not a refusal:
a row can be created by a screen that does not validate, a vendor can be unreachable, and
~20 catalog integrations have no vendor check on this plane at all. Reading silence as
failure would refuse every claim for projects whose credentials are perfectly good — R127 put
this predicate on the claim gate, so a strict reading here is a silent refusal of every run,
not a warning. Only a RECORDED REJECTION refuses.

The vocabulary is the UI's, minus the two states only a screen can be in (`unset` — no record
at all; `checking` — a render flag over an in-flight request). A state added here without a
sentence in `credentialState.ts` renders as nothing at all, so the two lists are checked
against each other by `apps/frontend/test/credential_state.test.mjs`.
"""

from .provenance import GRANT_EXPIRED, VALIDATED_AT, VALIDATION_ERROR
from .validate import checkable

#: The vendor answered and accepted it.
VALID = 'valid'

#: The vendor REFUSED it. The only state that refuses a run, and the only one that earns an
#: alarm on the screen.
INVALID = 'invalid'

#: The vendor says the GRANT IS GONE. Not the same as a refusal, and the difference is the
#: whole reason it is its own state: `invalid` means "this secret is wrong, give me another
#: one" and `expired` means "this is the right account, sign in to it again". One screen can
#: offer a button for each; one screen cannot offer a button for a distinction it cannot see.
#:
#: OUTSIDE `USABLE`, deliberately. An expired grant cannot push, so a run must refuse on it
#: rather than fail halfway through on whatever the vendor returns — with a message naming the
#: connection, which is the difference between a diagnosis and a stack trace.
EXPIRED = 'expired'

#: Nobody has asked yet, and asking is possible. Not a failure — a to-do.
UNCHECKED = 'unchecked'

#: Nobody has asked, and nothing here CAN ask: this plane has no vendor check for this
#: integration's credential. A distinct state rather than a permanent `unchecked`, because
#: "not checked yet" promises a check that will never arrive — an amber warning the user can
#: never clear, beside a button that can only fail. `checkable()` is what tells them apart.
STORED = 'stored'

#: What a run may proceed on. Everything except a recorded rejection and an expired grant —
#: see the module docstring for why silence is not a refusal, and `EXPIRED` for why a grant
#: that has ended is a refusal rather than silence.
#:
#: `EXPIRED` IS NOT IN HERE AND MUST NOT BE ADDED. It is the one change in this release with
#: production blast radius: `USABLE` is R127's claim-gate predicate, so a state added to it
#: lets a run spend a credential the vendor has already said is finished, and the failure
#: arrives mid-run as whatever the vendor returns rather than as a sentence naming the
#: connection.
USABLE = frozenset({VALID, UNCHECKED, STORED})


def record_state(public_config, *, can_check=True) -> str:
    """The state of the record described by `public_config`.

    `can_check` is `checkable(integration, execution_mode)` — supplied rather than derived
    because a `public_config` does not know its own integration, and a store that guessed
    would be a second registry.

    THE RUNGS ARE ORDERED BY EVIDENCE, strongest first. A recorded error beats a stale
    `validated_at`: `stamps()` writes both keys together, so a row carrying an error and a
    timestamp is one whose validation FAILED after an earlier success, and reading the
    timestamp first would report a rejected credential as working.

    `validated_at` present-but-empty with no message is still a REJECTION, and that rung is
    where the two readers used to part company: the gate treated it as a carried-over failure
    and the screen treated it as silence. It is a refusal — `stamps()` writes `None` there
    only for a verdict that failed — and it is the gate's reading that survived, because a
    reader that downgrades a recorded failure to "not asked yet" is the one that can spend a
    dead credential.
    """
    cfg = public_config or {}
    # A RUNG ABOVE `invalid`, and the order is the point. An expired grant is also a failed
    # validation, so `stamps()` writes an error message beside this flag — reading the error
    # first would classify every expired grant as a plain rejection and offer the wrong
    # remedy: a form asking for a new secret, when the secret was never the problem.
    if cfg.get(GRANT_EXPIRED):
        return EXPIRED
    if (cfg.get(VALIDATION_ERROR) or '').strip():
        return INVALID
    if cfg.get(VALIDATED_AT):
        return VALID
    if VALIDATED_AT in cfg:
        return INVALID
    return UNCHECKED if can_check else STORED


def usable(state) -> bool:
    """May a run proceed on a credential in this state?

    One predicate for the run gate, the claim gate and anything else that asks. An unknown
    state answers False rather than raising: a caller asking about a state this module has
    never heard of is asking about a reader that has drifted, and a refusal is the safe
    direction for a question whose True branch spends money.
    """
    return state in USABLE


def row_state(public_config, integration, execution_mode) -> str:
    """`record_state` for a row whose integration and plane are known — what both planes
    serve on `ConnectionRow.state`.

    The pairing exists so a host cannot serve a state computed with one `can_check` and a
    `can_check` field computed with another; `checkable` is called once, here.
    """
    return record_state(public_config, can_check=checkable(integration, execution_mode))
