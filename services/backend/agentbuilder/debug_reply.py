"""The finding, composed for someone reading a chat thread.

A LEAF: imports nothing, so either plane's agent step can call it with no chance of a
cycle, and the two copies can be compared as text.

WHY THIS IS CODE AND NOT A TEMPLATE. The reply used to be one binding —
`{{ investigate.output }}` — which is the model's `diagnosis` field verbatim, followed by
`Could not check: {{ investigate.not_reached }}`. Two things went wrong with that, and
both were visible the first time a human read the real thread. A `{{ ref }}` can only
SPLICE: `resolve_binding` stringifies whatever it finds, so an empty list renders as the
literal `[]` and a full one renders as a Python repr, brackets and quotes included. And
the four structured fields the Postmortem contract exists to produce — the suspects, the
evidence, the confidence, the unreached sources — never appeared at all, because a
template has no way to write a section only when its list is non-empty. Composing the
message where the fields still HAVE structure is the whole difference between a report
and a paragraph.

WHY THE MODEL IS NOT ASKED TO FORMAT IT. It could be told to return one ready-to-post
string, and that is exactly what the old lane effectively did — the wall of text was the
model's own idea of a reply. Layout is deterministic and cheap; leave it here, where it is
the same on every run, and spend the model's instructions on what it must SAY (short
headline, one idea per line) rather than on markup it will drift away from anyway.

TWO REGISTERS, ONE COMPOSITION. `report` is what the thread reads and `detail` is what the
"Show technical details" button reveals. The split is not about length: a channel contains
people who do not read code, and `packages/idempotency/key.py:build_key` in the first
message is how they learn this bot is not for them. What could not be checked stays in the
plain half regardless, because a caveat behind a button is a caveat nobody reads.

WHAT IS STILL THE MODEL'S. Every word. This module never invents, summarises or drops a
finding: it orders the fields, bullets the lists, and omits a section that has nothing in
it. The one transform it applies to prose is REFLOWING a single long block at sentence
boundaries — a 250-word paragraph is unreadable in a thread, and the run-28 diagnosis
arrived as exactly that — which changes where the newlines are and nothing else.
"""

#: A bulleted list is a scan, not a read. Past this many the reader is back to a wall, so
#: the tail says how many are missing and where the rest live — never silently dropped.
BULLET_CAP = 6

#: Prose this long, with no blank line in it, is a paragraph nobody reads in Slack.
REFLOW_OVER = 320


def _one_line(value) -> str:
    return ' '.join(str(value or '').split())


def _reflow(text: str) -> str:
    """One long unbroken block → one sentence per line. Anything the model already laid
    out (a blank line anywhere) is left exactly as written."""
    body = str(text or '').strip()
    if '\n' in body or len(body) <= REFLOW_OVER:
        return body
    out, start = [], 0
    for i in range(1, len(body) - 1):
        # a sentence end, a space, then something that starts a new sentence
        if (
            body[i - 1] in '.!?'
            and body[i] == ' '
            and (body[i + 1].isalnum() or body[i + 1] in '(`"*_')
        ):
            out.append(body[start:i].strip())
            start = i
    out.append(body[start:].strip())
    return '\n'.join(p for p in out if p)


def _undouble(text: str, head: str) -> str:
    """The body, minus the headline when the body opens with it. Both spellings of the
    duplicate happen: a model that repeats its own first sentence, and the fallback
    headline, which IS the diagnosis's first sentence by construction."""
    body = str(text or '').strip()
    if head and body.lower().startswith(head.rstrip('…').lower()[:120]):
        rest = body[len(head.rstrip('…')) :].lstrip(' .')
        return rest or ''
    return body


def _bullets(title: str, items, cap: int = BULLET_CAP) -> str:
    """A titled bullet list, or '' when there is nothing to say. The empty case is the
    point: `Could not check: []` is what a template produced, and it read as a defect."""
    lines = [_one_line(i) for i in (items or []) if _one_line(i)]
    if not lines:
        return ''
    shown, hidden = lines[:cap], len(lines) - cap
    body = '\n'.join(f'• {line}' for line in shown)
    if hidden > 0:
        body += f'\n• …and {hidden} more on the run'
    return f'{title}\n{body}'


def headline(out) -> str:
    """The one line a reader needs. The model writes it (the contract declares it); this
    falls back to the diagnosis's first sentence, because the SHORT reply binds this field
    and a blank one would post an empty line above the pull-request link."""
    got = _one_line((out or {}).get('headline'))
    if got:
        return got
    body = _one_line((out or {}).get('diagnosis') or (out or {}).get('output'))
    if len(body) <= 160:
        return body
    cut = body[:160]
    stop = max(cut.rfind('. '), cut.rfind('! '), cut.rfind('? '))
    return (cut[: stop + 1] if stop > 60 else cut.rsplit(' ', 1)[0] + '…').strip()


def report(out) -> str:
    """The PLAIN half, in the order a human reads it: what is wrong, why it happened, and
    what could not be checked.

    IT USED TO BE THE WHOLE FINDING, and the whole finding is written for an engineer.
    `file:line`, span names and a confidence label are what make everyone else in a channel
    stop reading, so they moved behind a button (`detail`). What did NOT move is
    `not_reached` — a diagnosis built on three of four systems must not read like one built
    on four, and the only version of that fact that holds is the one nobody has to press
    anything to see (R330).
    """
    out = out or {}
    head = headline(out)
    blocks = []
    if head:
        blocks.append(f'*{head}*')
    body = _reflow(_undouble(out.get('diagnosis') or out.get('output') or '', head))
    if body:
        blocks.append(body)
    # NAMED, and named LAST so it is the thing still on screen when the reader decides.
    # An unreachable source is the one fact that outranks the model's own confidence.
    blocks.append(_bullets("Couldn't check:", out.get('not_reached'), cap=99))
    return '\n\n'.join(b for b in blocks if b).strip()


def detail(out) -> str:
    """The TECHNICAL half: how sure it is, where it is, and why. Shown only to whoever asked
    for it — so it is free to be as specific as the evidence allows, which is the whole
    point of splitting the two. Empty when the step produced no structure, and an empty
    string is a button the reply does not draw."""
    out = out or {}
    confidence = _one_line(out.get('confidence'))
    blocks = [f'How sure I am: {confidence}' if confidence else '']
    blocks.append(_bullets('Where I think it is:', out.get('suspected_files')))
    blocks.append(_bullets('Why I think so:', out.get('evidence')))
    return '\n\n'.join(b for b in blocks if b).strip()


def unreached_block(out) -> str:
    """The "couldn't check" bullets, or '' when everything answered. The POSTED half, on
    every lane — never behind a button (R330)."""
    return _bullets("Couldn't check:", (out or {}).get('not_reached'), cap=99)


def with_answer_caveat(out):
    """An ANSWER-shaped output with the unreached sources appended to the posted text.

    The debug lane got this the day it shipped and the answer lane never did, so a run whose
    Sentry connection was dead read word for word like a run where everything answered. The
    resolver writes `not_reached[]` on every sourced step, not just the investigating one —
    the only thing missing was somewhere for it to land on this lane.

    It goes in `answer` (and in `output`, which is what the reply actually posts) rather
    than in the technical half, for the same reason the debug lane keeps it out of `detail`:
    a caveat behind a button is a caveat nobody reads.

    IDEMPOTENT, and it has to be: the local plane composes through here twice — once in
    `_shaped`, once in the `finish` that follows it — and the second pass is the one that
    sees the resolver's list rather than the model's.
    """
    block = unreached_block(out)
    text = str(out.get('answer') or '').strip()
    if not block or text.endswith(block):
        return out
    joined = f'{text}\n\n{block}'.strip()
    return {**out, 'answer': joined, 'output': joined}


def with_report(out):
    """`out` plus the fields a reply binds — for a DIAGNOSIS the plain `report`, the `detail`
    behind the button and a `headline` that is never blank; for an ANSWER the unreached
    sources appended to the posted half. A no-op for every other kind of step."""
    if not isinstance(out, dict):
        return out
    if out.get('diagnosis') or out.get('headline'):
        return {**out, 'headline': headline(out), 'report': report(out), 'detail': detail(out)}
    if 'answer' in out:
        return with_answer_caveat(out)
    return out


#: The headline a step that could not run publishes. Short, honest, and never a finding —
#: the only thing worse than a step that says nothing is one that invents a diagnosis.
DEGRADED_HEADLINE = "I couldn't finish this step"


def _declares_a_finding(declared) -> bool:
    """True when the step's skill contracts to return a DIAGNOSIS rather than free text.

    Read off the declared shape rather than guessed from the output, because the output is
    exactly what is missing: the step never ran. A free-form step gets `output` alone; a
    diagnosis-shaped one also gets the trio its reply and its gate bind by name."""
    names = {str(f).partition(':')[0].strip().rstrip('[]') for f in (declared or [])}
    return bool(names & {'diagnosis', 'headline'})


def degraded(passthrough, note, declared=()):
    """What a step that COULD NOT RUN publishes — shaped so the steps AFTER it still work.

    THE DEGRADE EXISTS SO A LANE CAN KEEP GOING AND STILL SAY SOMETHING, and for months it
    did neither. The dict it returned carried `stub` and `note` and nothing else: `stub` is
    written in five places and read in none, so the executor settled the node DONE, and
    with no `output` and no `report` every binding downstream died. A green step AND total
    silence, from one return statement (uat, 2026-09-14 — `no field 'report' in
    'dar_investigate.report'`, and the person who asked was never told anything).

    So the degraded output now satisfies the contract the degrade exists to protect. `note`
    is unchanged and still says why. `output` is the same sentence, because that is the
    field every reply, gate and summariser reaches for first. A step whose skill DECLARES a
    diagnosis additionally gets `headline`/`report`/`detail` through the ordinary composer,
    so a reply bound to `report` renders the honest failure instead of failing to resolve.

    IT NEVER INVENTS A FINDING. `detail` composes empty (no confidence, no suspects, no
    evidence), which is also what stops the reply drawing a "Show technical details" button
    over an apology. The text is what happened, not what might have been wrong.
    """
    out = {**passthrough, 'stub': True, 'note': note, 'output': note}
    if _declares_a_finding(declared):
        out = {**out, 'headline': DEGRADED_HEADLINE, 'diagnosis': note}
    # Through the ordinary composer, so a degraded diagnosis is assembled by exactly the
    # code a real one is — and stays idempotent when `finish` composes again after it.
    return with_report(out)
