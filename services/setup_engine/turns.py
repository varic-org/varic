"""A setup message, turn by turn: the agent's turn, Varic's verdict and corrections, what the
person is left with at the end of it, the words a turn ends on, and an Auto / Manual flip.
Split from `conversation.py` at the 500-line wall; `Conversation` keeps a one-line method
for each, so callers and tests are unchanged.
"""

from __future__ import annotations

import time

from setup_engine import deploy_turn, untracked_guard, verdict
from setup_engine.budget import AUTONOMY, MAX_CORRECTIONS, Budget
from setup_engine.inbox import AUTO_YES
from setup_engine.prose import question_in

WORKING, WAITING, DONE, PAUSED, STOPPED = 'working', 'waiting_for_you', 'done', 'paused', 'stopped'


def set_autonomy(conv, value: str) -> None:
    """Auto / Manual flipped mid-run: the next step follows it. To Auto, the open cards
    Auto covers are answered yes, so the step waiting on one runs without a click."""
    conv.autonomy = value if value in AUTONOMY else 'manual'
    conv.inbox.auto = conv.autonomy == 'auto'
    for ask_id in conv.inbox.covered() if conv.inbox.auto else ():
        conv.inbox.answer(ask_id, AUTO_YES)
    conv.inbox.tell(
        'They switched setup to Auto: machine-level steps run without asking now; what '
        'deletes data and every secret still ask.'
        if conv.inbox.auto
        else 'They switched setup to Manual: machine-level steps ask first again.'
    )


def on_hold(conv, holding: bool) -> None:
    """Time spent waiting on the person is not working time (`budget`)."""
    budget = conv.shell.budget if conv.shell is not None else None
    if budget is not None:
        (budget.hold if holding else budget.resume)()


def release(conv, judged=False) -> None:
    """Say the held words. At a turn's end (`judged`: its verdict, None for no result
    block) words ending on a question with nothing asked become a question card: the
    agent wrote as prose what it should have asked with `ask_user`."""
    text, conv._held = conv._held, ''
    # A turn let go at Stop can still finish a sentence; the thread already said stopped.
    if not text or conv.cancel.is_set():
        return
    asked = question_in(text) if judged is None and not conv.inbox.pending() else None
    said = asked['lead'] if asked else text
    if asked and conv.inbox.names_refused(asked['question']):
        # A refused command asked again in prose: the no stands, and nothing is put up.
        asked = None
    granted = conv.inbox.names_granted(asked['question']) if asked else ''
    if granted:
        # A granted kind asked again in prose: the yes stands, and the agent is told so.
        asked = None
        conv.inbox.tell(
            f'They already said yes to this ({granted}) for this run. Do not ask again; '
            'run it and carry on.'
        )
    if said:
        conv._emit({'event': 'said', 'text': said})
    if asked:
        conv.inbox.pose(
            asked['question'], options=asked['options'], recommended=asked['recommended']
        )


#: The turn ended on an empty message (`silent`).
EMPTY_NUDGE = (
    'Your last message was empty: no words, no result block, no question, so the person sees '
    'nothing. If the work is not done, carry on with the next step. If it is done or blocked, '
    'end with the runbook and the setup-result block saying so.'
)

#: The turn did work and ended on prose with no result block and no question (`silent`).
NO_RESULT_NUDGE = (
    'Your last message did work but ended without the setup-result block, so Varic cannot '
    'check the app and the person is left with no verdict. If the work is not done, carry on '
    'with the next step. If it is done or blocked, end with the runbook and the setup-result '
    'block saying so. If you need the person, ask with `ask_user`.'
)


def silent(conv, text: str, judged, finish: bool) -> str:
    """The nudge a turn's end needs, '' for none. Empty: no words held, no result, nothing
    asked. Unfinished: words, but after work this message, with no result block, no question
    and no earlier result to check again (run 7, 2026-12-10: "All required services are
    running." and the run sat at "done" with no runbook, never signed in). A question only
    answered is neither. Nobody waiting to be heard -- a message of theirs is the next turn."""
    if not (
        judged is None
        and not finish
        and not conv.cancel.is_set()
        and not conv.inbox.pending()
        and not conv.inbox.has_mail()
        and not getattr(conv.shell.budget, 'stopped', '')
    ):
        return ''
    words = (text or '').strip()
    if not words and not conv._held:
        return EMPTY_NUDGE
    unfinished = (
        words
        and not conv._answer
        and not (conv.outcome or {}).get('verified')
        and not question_in(words)
        and verdict.acted(conv.shell, conv.shell.mark)
    )
    return NO_RESULT_NUDGE if unfinished else ''


def again(conv, judged, budget) -> dict | None:
    """The verdict a turn ends on. One that brought no new result while the last result stands
    unverified gets that result's end check again, as the app is now: "all running" in prose
    is never settled on the old verdict, an open card does not freeze it, and an app that
    came back is seen. A result that works is `verdict.recheck`'s; one that said what blocks
    it, or runs on less than it should with nothing dead, stands until a new result."""
    out = conv.outcome or {}
    if judged is not None or not conv._answer or out.get('verified'):
        return judged
    if conv.cancel.is_set() or conv.inbox.has_mail() or budget.over():
        return None
    log = conv.shell.log
    if deploy_turn.limited(out):
        # Varic's stop report stands until the agent tries again, not until it is asked about.
        if not verdict.acted(conv.shell, conv.shell.mark):
            return None
    elif out.get('blocked_by') or (out.get('partial') and not out.get('exited')):
        return None
    at = conv._answer_at
    # Only something started this message can still be coming up: nothing else is waited for.
    judged = conv._judge(conv._answer, None if verdict.started(log[conv.shell.mark :]) else 0)
    conv._answer_at = at
    if judged['verified'] and verdict.acted(conv.shell, at):
        return _runbook_now(conv, budget)
    if out.get('down_now') and not (judged['verified'] or judged['partial']):
        judged = conv.outcome = {**judged, 'down_now': True}
    return judged


def _runbook_now(conv, budget) -> dict:
    """The check passes on a runbook written before what the agent did since: one turn, out
    of the message's corrections, for the runbook as it now stands, judged like any result.
    None left, or none given: partial -- a runbook nobody checked as written is not verified."""
    if budget.corrections < MAX_CORRECTIONS[conv.autonomy]:
        budget.corrections += 1
        answer = conv._judge(conv._turn(verdict.RUNBOOK_NOW, 5))
        conv._seq.flush()
        conv._release(answer)
        if answer is not None:
            return answer
    conv.outcome = verdict.stale(conv.outcome)
    return conv.outcome


def message(conv, prompt: str, fresh: bool = True) -> None:
    """One message from the person, answered: the agent's turn, then Varic's verdict on
    any result block (or, with none, on the last one again), then correction turns of its
    own while the verdict fails -- MAX_CORRECTIONS of them per message from the person.
    A correction gives way to the person: anything they said is the next message. `fresh`:
    the person typed it; else it is Varic's own note, continuing their last message."""
    conv._set(WORKING)
    conv.shell.begin_message()
    # A new budget only for a message from the person; Varic's own notes continue theirs.
    budget = conv.shell.budget
    if fresh or budget is None:
        budget = conv.shell.budget = Budget(
            cancel=conv.cancel,
            project=conv.inbox.env.get('COMPOSE_PROJECT_NAME', ''),
            sandboxed=getattr(conv.shell.machine, 'sandboxed', False),
        )
    budget.resume()
    finish = conv.shell.finish_now = conv._finish
    text = conv._turn(prompt + (f'\n\n{verdict.FINISH_NUDGE}' if finish else ''))
    conv._seq.flush()
    conv._emit({'event': 'planned', 'steps': len(conv.shell.log)})
    judged = conv._judge(text)
    nudge = silent(conv, text, judged, finish)
    if nudge:
        # Ended on nothing, or on prose after work with no result (runs 6 and 7, 2026-12-10).
        # Once per message: carry on, or say where it stands.
        text = conv._turn(nudge)
        conv._seq.flush()
        judged = conv._judge(text)
    conv._release(judged)
    # Said while the turn was in flight, it binds this message all the same.
    finish = finish or conv._finish
    if judged is None and (conv._finish or budget.stopped) and not conv.cancel.is_set():
        # Told to finish, or out of budget, and it did not: one more turn, nothing to do
        # but answer.
        conv.shell.finish_now = True
        nudge = budget.nudge() if budget.stopped else verdict.FINISH_NUDGE
        judged = conv._judge(conv._turn(nudge, 5))
        conv._seq.flush()
        conv._release(judged)
    if not conv.inbox.has_mail():
        conv._finish = conv.shell.finish_now = False
    # Corrections answer work: a result, something the agent did, or a note of Varic's own (a
    # card answered). A question from the person that it only answered gets the check again
    # and no more. "finish" is binding: what the nudge produced is that message's result,
    # and nothing is sent after it -- no check again, no runbook turn, no correction.
    correct = not finish and (
        not fresh or judged is not None or verdict.acted(conv.shell, conv.shell.mark)
    )
    if not finish:
        judged = again(conv, judged, budget)
    limit = MAX_CORRECTIONS[conv.autonomy]
    while correct and budget.corrections < limit:
        if judged is None or conv.cancel.is_set() or conv.inbox.has_mail() or budget.over():
            break
        if judged['verified'] or conv.inbox.pending():
            break
        if judged['blocked_by']:
            if (
                deploy_turn.limited(judged)
                or judged.get('own_runtime')
                or budget.challenged
                or not verdict.unforced(conv)
            ):
                break
            # A wall nothing forced: once, it is asked whether it cannot remove it itself.
            budget.challenged = True
            budget.corrections += 1
            answer = conv._judge(conv._turn(verdict.CHALLENGE, 10))
            conv._seq.flush()
            conv._release(answer)
            if answer is None:
                break
            judged = answer
            continue
        if judged['partial'] and not judged['exited']:
            # It runs, on less than it should: only a part that died is the agent's to fix.
            break
        budget.corrections += 1
        conv._emit(
            {'event': 'fix_applied', 'action': 'correct_end_check', 'attempt': budget.corrections}
        )
        said = verdict.complaint(judged, last=budget.corrections == limit)
        answer = conv._judge(conv._turn(said, 10))
        conv._seq.flush()
        conv._release(answer)
        judged = again(conv, answer, budget) or judged
    if judged is None and (conv.outcome or {}).get('verified') and not conv.cancel.is_set():
        conv.outcome = conv.redactor.event(verdict.recheck(conv))
    budget.hold()
    report = budget.report()
    if report and not conv.cancel.is_set():
        conv.outcome = conv.redactor.event(verdict.stopped(conv, report, time.monotonic()))


def settle(conv) -> None:
    """The turn is over and it is the person's move. WAITING only while a question is
    open: a turn that asked nothing is done, carrying whatever verdict it reached, or the
    page says "Waiting for your answer" over no question at all."""
    out = conv.outcome = stand_ins(conv, conv.outcome)
    if out and (out.get('verified') or out.get('partial') or deploy_turn.limited(out)):
        # Finished: whatever it asked along the way is moot now, and a card left open
        # would say "Waiting for your answer" under "It's running".
        conv.inbox.withdraw('finished')
    pending = conv.inbox.pending()
    if not pending:
        conv._set(DONE)
        conv._emit({'event': 'done', 'outcome': out})
        return
    conv._set(WAITING)
    conv._emit({'event': 'waiting', 'pending': pending, 'outcome': out})


def linger(conv) -> float:
    """How long a settled turn keeps the box for the person. A verified result that asked
    nothing is the end of the job (R865): it rests now, so the template is saved, the box goes
    back and "Done" asks nothing more of anyone. A later message resumes it like any pause."""
    verified = conv.state == DONE and (conv.outcome or {}).get('verified')
    return 0 if verified else conv.idle_s


def stand_ins(conv, out):
    """A result that works only because a command wrote code the project does not have is
    not a working setup (R743 §5): blocked, naming the files, and nothing is saved."""
    shell = conv.shell
    if not out or not (out.get('verified') or out.get('partial')) or shell is None:
        return out
    placed = {shell.machine.display(p) for p in shell._written}
    hits = untracked_guard.scan(shell._originals.root, shell._originals, placed, shell._ignored)
    if not hits:
        return out
    said = untracked_guard.blocked(hits)
    return conv.redactor.event(
        {**out, 'verified': False, 'partial': False, 'blocked_by': said, 'stand_ins': hits}
    )


def end(conv, state: str) -> dict | None:
    conv._set(state)
    if state == STOPPED:
        # A pause keeps its questions: an answer to one starts the next run with it.
        conv.inbox.withdraw('stopped')
    # A stopped conversation is continued by the next message exactly like a paused one,
    # so it leaves the same digest.
    conv._emit({'event': 'paused' if state == PAUSED else 'stopped', 'digest': conv.digest()})
    return conv.outcome
