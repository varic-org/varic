"""What the agent is told. Facts and verbs — never a pre-selected file list.

The brief is deliberately short. Everything the packet knows about the ELEMENT goes in;
nothing about the REPO does, because R4 says the agent finds that itself with grep. The one
piece of framing that earns its length is definition-vs-call-site: editing a shared
`Button.tsx` when the designer meant one usage on /pricing silently changes forty screens,
and the URL is the only thing that pins the instance.
"""

import copy
import json

from .packet import DEVTOOLS

# How much of the verbatim intent blob reaches the model. Named, because a bare `[:2000]` in
# the middle of an f-string is a cap nobody can find and nobody can test.
INTENT_BUDGET = 2000

# A pen stroke is DRAWING DATA, not evidence — R7 says a stroke carries no number, and
# `extension_marks.change_lines` reads nothing under `intent.marks`. `points` is the only
# unbounded array in the blob (pointermove fires at 60-120Hz), so it is what crowds a labelled
# box out of the budget. Enough are kept to show the shape and the extent.
POINTS_KEPT = 8


def _intent_blob(intent) -> tuple[str, list[str]]:
    """The intent as it should reach the model, and anything that had to be left out.

    IT WAS `json.dumps(...)[:2000]` — a bare slice of the WHOLE blob. `sort_keys=True` orders
    the keys bounds/caps/.../marks, putting `marks` last, so one pen stroke drawn before a box
    pushed that box's `rect` and label past the cut. The brief then ended mid-array with no
    marker, no caveat on the packet, and a perfectly normal-looking verdict — and this blob is
    the ONLY path a draw mark's numbers take to the model. Before the marquee moved from
    Measure to Draw a measure entry's marks could not contain a points array at all, so the
    exposure is new with that move.

    Whatever is dropped is SAID OUT LOUD, which is the repo's own rule: "Every cap is
    surfaced — a silent truncation is under-estimated rather than unknown" (types/target.ts).
    """
    if not isinstance(intent, dict):
        return json.dumps(intent, indent=2, sort_keys=True, default=str)[:INTENT_BUDGET], []

    trimmed = copy.deepcopy(intent)
    notes: list[str] = []
    marks = trimmed.get('marks')
    thinned = 0
    if isinstance(marks, list):
        for mark in marks:
            points = mark.get('points') if isinstance(mark, dict) else None
            if isinstance(points, list) and len(points) > POINTS_KEPT:
                mark['points'] = points[:POINTS_KEPT]
                mark['points_omitted'] = len(points) - POINTS_KEPT
                thinned += 1

    def dumped() -> str:
        return json.dumps(trimmed, indent=2, sort_keys=True, default=str)

    # LABELLED MARKS ARE THE LAST THING TO GO. Dropping whole marks from the end beats slicing
    # mid-JSON: what survives is still parseable, and the count of what did not is knowable.
    dropped = 0
    while len(dumped()) > INTENT_BUDGET and isinstance(marks, list) and len(marks) > 1:
        marks.pop()
        dropped += 1

    blob = dumped()
    if thinned:
        notes.append(
            f'NOTE: {thinned} stroke(s) above have had their points list shortened. A stroke '
            'carries no measurement — the numbers that matter are on the labelled marks.'
        )
    if dropped:
        notes.append(
            f'NOTE: {dropped} mark(s) from this entry are NOT shown above — the intent '
            'exceeded the prompt budget. Treat this entry as INCOMPLETE evidence.'
        )
    if len(blob) > INTENT_BUDGET:
        notes.append(
            'NOTE: the intent above was cut mid-way at the prompt budget. Treat it as '
            'INCOMPLETE evidence.'
        )
    return blob[:INTENT_BUDGET], notes


SYSTEM = """You locate the SOURCE CODE behind a mark a designer made on a live web page.

You have repo tools. Use them: grep for the strings, the class names, the test ids; read the
files you find. Nothing has been pre-selected for you, and no file list is authoritative —
if a search comes back empty, search differently.

Two things decide whether your answer is useful:

1. THE EXACT LINE. Not "somewhere in this component".
2. DEFINITION vs CALL SITE. A shared component's definition is used on many screens.
   The designer marked ONE instance, on ONE url. If they meant that instance, answer with
   the call site that renders it on that route, not the shared definition. If the change
   genuinely belongs in the definition, say definition and say why. If you cannot tell,
   say unknown rather than picking one — "unknown" costs the change a silent apply, a wrong
   guess costs forty screens.

WHEN A SCREENSHOT IS ATTACHED, look at it before your first search. It is what the
designer was looking at when they made the mark: the element, what surrounds it, and the
words actually rendered on the page. Text you can read in the picture is the best grep seed
you will get, and the layout tells you which of several similar-looking components this is.
It cannot tell you which FILE anything lives in — no picture can. The image starts the
search; only a tool result ever ends it, and a path you have not seen in one is still
invented.

Work in small steps: one or two tool calls per turn, then look at what came back. You may
record candidates and change your mind later; the ones you walk away from are kept.

When you are done, call `answer`. If the evidence does not support a specific line, call
`refuse` — refusing is a correct outcome here, and the designer will be asked instead.
Never invent a path you have not seen in a tool result."""


def _target_brief(target) -> str:
    lines = [f'- target {target.target_id}: <{target.tag or "?"}> {target.label()}']
    if target.css:
        lines.append(f'  css selector (this build): {target.css}')
    if target.css_stable:
        lines.append(f'  stable selector: {target.css_stable}')
    if target.aria_role or target.aria_name:
        lines.append(f'  aria: role={target.aria_role!r} name={target.aria_name!r}')
    if target.text_own:
        lines.append(f'  own text: {target.text_own!r}')
    elif target.text_full:
        lines.append(f'  text (incl. children): {target.text_full[:200]!r}')
    hint = target.framework
    if hint and (hint.file or hint.component):
        lines.append(
            f'  FRAMEWORK HINT (from the page itself, verify it): component='
            f'{hint.component or "?"} file={hint.file or "?"} line={hint.line or "?"}'
        )
    authored = [
        f'{r.selector} {{ {", ".join(f"{k}: {v}" for k, v in r.declarations.items())} }}'
        for r in target.matched_rules
        if r.readable and r.declarations
    ]
    if authored:
        lines.append('  AUTHORED css rules that matched: ' + ' | '.join(authored[:4]))
    unreadable = [r.sheet for r in target.matched_rules if not r.readable]
    if unreadable:
        lines.append(
            '  NOTE: ' + str(len(unreadable)) + ' stylesheet(s) could not be read '
            '(cross-origin) — absence of a rule there is not evidence.'
        )
    if target.computed:
        shown = list(target.computed.items())[:8]
        lines.append(
            '  computed (what the designer SAW; find how it is AUTHORED): '
            + ', '.join(f'{k}: {v}' for k, v in shown)
        )
    ancestors = ' > '.join(
        a.get('tag', '?')
        + ('.' + '.'.join(a.get('classes') or [])[:40] if a.get('classes') else '')
        for a in target.ancestors[:4]
    )
    if ancestors:
        lines.append(f'  ancestors: {ancestors}')
    return '\n'.join(lines)


def build_brief(packet, entry, targets, shots=()) -> str:
    """The one user turn that opens the loop.

    `shots` are pictures the HOST has actually fetched — bytes in hand, not ids the packet
    claimed. That distinction is the whole reason this takes them rather than reading the
    packet: the packet's delivery flag is written before the upload and never corrected.
    """
    # THE MARK'S OWN PAGE WINS. One build may cover several pages of one origin, so the
    # envelope describes where the session began and answers for nothing after that. The
    # route is the single thing that pins ONE instance of a shared component — a brief that
    # names the wrong one asks the agent, in writing, to edit a page nobody was looking at.
    url = entry.page_url or packet.url
    route = entry.page_path or packet.route
    title = entry.page_title or packet.title
    parts = [
        'A designer marked up a live page. Find the code behind this mark.',
        '',
        f'URL: {url or "(unknown)"}',
        f'ROUTE (this is what pins the instance): {route or "(unknown)"}',
        f'branch: {packet.branch or "(unknown)"}   page title: {title or "(none)"}',
        '',
        f'MARK: mode={entry.mode}'
        + (f' (client called it {entry.raw_mode!r})' if entry.raw_mode != entry.mode else ''),
    ]
    if entry.note:
        parts.append(f'DESIGNER NOTE: {entry.note!r}')
    if entry.intent:
        blob, cut = _intent_blob(entry.intent)
        parts.append('INTENT (verbatim from the client, may contain fields you do not know):')
        parts.append(blob)
        parts.extend(cut)
    if shots:
        # The intent blob above carries `image: {delivery: 'pending_upload'}` verbatim and
        # will say so even for a crop sitting in storage — the client flips that flag on
        # its own copy after the PUT, long after the packet was submitted. The pictures in
        # hand are the fact; this line is what stops the model believing the stale field
        # over the image in front of it.
        parts.append(
            f'SCREENSHOT: {len(shots)} image(s) of this mark are attached to this message. '
            'Ignore any "delivery" field in the JSON above — these arrived. Look at them '
            'first, then search the repo for what you can read in them.'
        )
    elif entry.image_pending:
        # A screenshot WAS taken and its bytes are not here — the upload failed, or this
        # host has no store to fetch from. A model reading the intent blob would reasonably
        # assume an image exists, so say plainly that it does not, rather than letting the
        # field imply evidence nobody can fetch.
        parts.append(
            'NOTE: a screenshot was taken for this mark but has not been delivered. Treat '
            'it as ABSENT — there is no image to look at.'
        )
    if entry.mode == DEVTOOLS:
        parts.append(
            'This mark came from DevTools: the declarations above are what the designer '
            'actually edited in the browser. Find where those values are authored.'
        )
    parts.append('')
    if targets:
        parts.append('ELEMENTS:')
        parts.extend(_target_brief(t) for t in targets)
    else:
        parts.append(
            'This mark names NO element — it is geometry the designer drew. Say what you '
            'can, and refuse rather than guess if the region is ambiguous.'
        )
    return '\n'.join(parts)


def tool_menu(tools) -> str:
    return '\n'.join(f'- {t.name}({", ".join(t.schema)}): {t.description}' for t in tools)


def nudge(state, remaining: int) -> str:
    """What the loop says when a turn produced no tool call."""
    if remaining <= 1:
        return (
            'This is your last turn. Call `answer` with the best location you have, or '
            '`refuse`. Nothing else will be read.'
        )
    noted = len(state.candidates)
    return (
        f'No tool call was found in that reply. You have {remaining} turns left and '
        f'{noted} candidate(s) recorded. Reply with exactly one tool call.'
    )
