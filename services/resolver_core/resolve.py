"""The resolution loop: one agent with repo tools, per mark. Plan §8.1.

Shape, and why:

  * ONE agent, not a committee. R3 — every component that must AGREE is a failure surface,
    and our own five-oracle decision pipeline produced silence.
  * The LOOP lives here, not behind the model seam, so backtracking, the step budget and
    the tool dispatch are all deterministic and testable with a fake model.
  * The BAND is computed after the loop, from repo facts this library gathered itself
    (`evidence.py`), never from what the agent said about its own answer. The agent's
    self-report is applied last and can only downgrade.
  * Every outcome — answered, refused, or out of budget — produces a typed verdict. A run
    that returns nothing to log is a run that cannot be learned from (§8.5).

What is NOT here, deliberately: PR generation, the ask-back UI, workflow wiring, any
endpoint. `Resolution.needs_question` is where the ask-back plugs in; `VerdictSink` is
where the log plugs in.
"""

from dataclasses import dataclass, field

from . import evidence as ev
from . import packet as pk
from . import resolve_prompt as rp
from .resolve_tools import TERMINAL, TOOLS, dispatch
from .seams import Turn
from .verdict import UNKNOWN_KIND, Candidate, ResolutionVerdict

DEFAULT_MAX_STEPS = 12

# How many pictures ONE mark may carry into the loop.
#
# THIS IS A COST CAP, not a taste judgement. The `ModelRunner` seam is stateless by
# contract — the whole transcript is re-sent every turn — so an image attached to the
# opening brief is paid for on every one of up to `max_steps` calls. A 1600px crop is
# roughly 1.5k tokens, so one picture across a 12-step budget is ~18k tokens for a single
# mark. Two is the point where a marginal second angle stops being worth doubling that.
#
# Not stripping the image after turn one, deliberately: the model is expected to look again
# once it has grep results in hand, and a picture that vanishes mid-conversation is a
# transcript that contradicts what the first turn said was attached.
MAX_SHOTS_PER_MARK = 2


@dataclass
class LoopState:
    step: int = 0
    candidates: list = field(default_factory=list)
    answer: dict | None = None
    refusal: str = ''
    tool_calls: list = field(default_factory=list)

    @property
    def done(self) -> bool:
        return self.answer is not None or bool(self.refusal)


@dataclass
class Resolution:
    verdict: ResolutionVerdict
    assessment: ev.Assessment

    @property
    def needs_question(self) -> bool:
        """Class C, or a refusal: ask the designer (plan §8.4), never guess. The QUESTION
        itself is not built here — it is picture-based multiple choice built by the outer
        arc from this packet's own crops."""
        return self.verdict.refused or self.assessment.must_ask

    @property
    def applies(self) -> bool:
        return self.verdict.chosen is not None and not self.needs_question


def shots_for(entry, targets, shots) -> tuple:
    """The pictures this mark actually HAS, bytes in hand.

    Every id the packet declared is offered to the store and the store decides — including
    ids whose `delivery` still says `pending_upload`, because that flag is written before
    the upload and never corrected server-side (see `packet.declared_image_id`). A store
    that says None is the same answer as no picture at all, and the caller must not care
    which of the several reasons it was.

    A store that RAISES is also no picture. This runs per mark inside a loop whose whole
    point is that one bad mark never stops the rest (§8.3), and an unreachable image is
    nowhere near a good enough reason to fail a build that can still find the code.
    """
    if shots is None:
        return ()
    out = []
    for asset_id in pk.declared_shot_ids(entry, targets):
        if len(out) >= MAX_SHOTS_PER_MARK:
            break
        try:
            found = shots.fetch(asset_id)
        except Exception:  # noqa: BLE001 — an image is never worth failing a mark over
            found = None
        if found is not None:
            out.append(found)
    return tuple(out)


def _run_loop(model, repo, packet, entry, targets, max_steps: int, shots=()) -> LoopState:
    state = LoopState()
    transcript = [
        Turn(role='user', text=rp.build_brief(packet, entry, targets, shots), images=shots)
    ]
    while state.step < max_steps and not state.done:
        state.step += 1
        reply = model.run_turn(system=rp.SYSTEM, transcript=transcript, tools=TOOLS)
        transcript.append(Turn(role='assistant', text=reply.text, calls=reply.calls))
        if not reply.calls:
            transcript.append(Turn(role='user', text=rp.nudge(state, max_steps - state.step)))
            continue
        for call in reply.calls:
            state.tool_calls.append(call.name)
            result = dispatch(call, repo, state)
            transcript.append(
                Turn(role='tool', tool_name=call.name, tool_result=result, text=result)
            )
            if call.name in TERMINAL and state.done:
                break
    return state


def resolve_entry(
    packet, entry, *, repo, model, sink=None, max_steps: int = DEFAULT_MAX_STEPS, shots=None
) -> Resolution:
    """Resolve ONE mark to a location, banded by evidence class.

    `shots` is an optional `seams.ShotStore`. With one, the designer's own screenshot opens
    the conversation — which is how a human reads a mark, and how the same problem is put to
    a coding agent by hand. Without one the loop is byte-for-byte what it was: the picture
    is EVIDENCE FOR THE SEARCH and never for the answer, so nothing about banding, the
    verdict, or what may be applied changes with it.
    """
    targets = packet.entry_targets(entry)
    pictures = shots_for(entry, targets, shots)
    state = _run_loop(model, repo, packet, entry, targets, max_steps, pictures)

    signals = ev.gather_signals(entry, targets, repo)
    assessment = ev.classify(entry, targets, signals)

    chosen = None
    refused = True
    refusal_reason = state.refusal
    if state.answer is not None:
        chosen = state.answer['location']
        refused = False
        state.candidates.append(
            Candidate(
                location=chosen,
                why=state.answer.get('why', ''),
                step=state.step,
                chosen=True,
            )
        )
        assessment = ev.apply_model_report(assessment, state.answer.get('confidence'))
        if chosen.kind == UNKNOWN_KIND:
            assessment = ev.downgrade(
                assessment,
                ev.CLASS_C,
                'the agent could not say whether this is the definition or the call site',
            )
    elif not refusal_reason:
        refusal_reason = f'step budget exhausted after {state.step} turns with no answer'

    for candidate in state.candidates:
        if chosen is not None and candidate.location == chosen:
            candidate.chosen = True

    verdict = ResolutionVerdict(
        packet_id=packet.packet_id,
        entry_id=entry.entry_id,
        route=packet.route,
        mode=entry.mode,
        candidates=state.candidates,
        chosen=chosen,
        evidence_class=assessment.evidence_class,
        band_action=assessment.action,
        evidence_reasons=list(assessment.reasons),
        signals=signals.to_dict(),
        model_class_report=assessment.model_report,
        model_downgraded=assessment.downgraded,
        question_asked=refused or assessment.must_ask,
        refused=refused,
        refusal_reason=refusal_reason,
        steps=state.step,
        tool_calls=list(state.tool_calls),
        saw_images=len(pictures),
    )
    if sink is not None:
        sink.record(verdict)
    return Resolution(verdict=verdict, assessment=assessment)


def resolve_packet(
    packet, *, repo, model, sink=None, max_steps: int = DEFAULT_MAX_STEPS, shots=None
) -> list:
    """Every ACTIVE mark in the packet, in order. One bad mark never stops the rest —
    plan §8.3, never block the whole build."""
    return [
        resolve_entry(
            packet, entry, repo=repo, model=model, sink=sink, max_steps=max_steps, shots=shots
        )
        for entry in packet.active_entries()
    ]
