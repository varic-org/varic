"""The ONE objective a build's coding run receives (EVIDENCE_THROUGH_PLAN §5).

This replaces `extension_stream._what_to_do`, and the difference is the whole design:
the old text carried a resolver's VERDICT (`WHERE: path:line — change ONLY this`); this
carries the mark's raw EVIDENCE — note, page, selectors, on-page text, measured px,
duplicate discriminators — and the coding agent, which has the repo and real tools,
finds the code. Share the trace, not the verdict.

A LEAF-ISH module: it reads the parsed packet (`resolver_core.packet`) and the two leaf
helpers (`extension_marks`, `extension_ingest.entry_ref`) and touches no model, no DB,
no clock — so rendering is unit-testable without a database and can never take a build
down. Callers guard per-mark rendering anyway (`_block` is wrapped): a mark whose open
payload defeats the renderer still ships as a minimal block, because a build must never
fail over the prose of one mark.

NO IMAGE LINES, ON PURPOSE (§5's multi-model floor): the server cannot know the harness,
and pi agents are image-blind today. Text evidence must always suffice
alone; the RUNNER, which owns `RuntimeProfile` and the worktree, injects the
screenshot-path lines beside this objective when the harness declares `images`.

NO SOURCEMAP ARCHAEOLOGY: the `Source hint` line reuses only what the PACKET carries
(`identity.framework` — the same field that fed the old resolver's `framework_file`
signal). There is no repo here to check it against, and the line says so ("via
sourcemap") rather than asserting the file exists.
"""

from resolver_core.packet import DEVTOOLS, DRAWING, REGION

from . import marks as extension_marks
from .ingest import entry_ref

# The standing rules — encoded once, not per-run prose. The trailer and the
# VARIC-MARK-RESULT line are MACHINE-READ (the runner's completion payload and the
# ledger stamping parse them), so their exact shapes are contract, not style.
TRAILER_PREFIX = 'Varic-Mark:'
RESULT_PREFIX = 'VARIC-MARK-RESULT:'

RULES = f"""RULES — these govern every mark above:
- Work the marks in order, top to bottom.
- ONE COMMIT PER MARK. That is what lets a wrong change be dropped alone.
- Every commit message MUST contain that mark's trailer line — `{TRAILER_PREFIX} <mark key>` —
  on its own line. The trailer, never the commit order, is how each commit is matched
  back to its mark.
- When you are torn between candidate code locations, pick the best-supported one and
  NAME the runner-up and why you ruled it out in the commit message.
- When a mark says what it applies to, follow it: "only this element" means that one
  instance even when its siblings share the rule; "all N matching elements" means the
  shared rule. When it does not say, decide from the change's nature (content -> this one
  instance; style -> usually the component) and SAY which you chose in the commit message.
- A mark you cannot place: do NOT commit for it. Instead include in your final output a
  line of exactly this form:
  {RESULT_PREFIX} <mark key> could_not_place — <short reason>
- For region/draw marks: the note is about the PRIMARY element the box wraps unless the
  note itself names something else; containers listed as context are not the target.
  When a mark has a screenshot, READ it before choosing what to change.
- Never widen beyond the marks. Do not tidy neighbouring code."""


def _one_line(value, cap: int = 200) -> str:
    """Open-payload text as one printable line. Defensive: any type, any length."""
    text = value if isinstance(value, str) else ('' if value is None else str(value))
    text = ' '.join(text.split())
    return text[:cap]


def _descriptor(item) -> str:
    """One captured element (or duplicate) as a line, from whatever the client sent.

    `duplicates` and `elements` are phase-1 extension fields riding the OPEN intent
    payload — an old packet lacks them, a new client may reshape them. So this reads a
    handful of likely keys and falls back to printing the dict small, never raising.
    """
    if isinstance(item, str):
        return _one_line(item)
    if not isinstance(item, dict):
        return _one_line(item)
    bits = []
    for key in ('selector', 'css', 'css_stable', 'tag', 'role'):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            bits.append(_one_line(value, 120))
            break
    text = item.get('text') or item.get('normalized')
    if isinstance(text, str) and text.strip():
        bits.append(f'text "{_one_line(text, 80)}"')
    for key in ('discriminator', 'where', 'ancestry', 'note'):
        value = item.get(key)
        if isinstance(value, str) and value.strip():
            bits.append(_one_line(value, 160))
    if bits:
        return ' — '.join(bits)
    return _one_line(str(item), 160)


def _ancestry(target) -> str:
    """One line of ancestry, nearest first — position facts, never a judgment."""
    names = []
    for ancestor in target.ancestors or []:
        if not isinstance(ancestor, dict):
            continue
        tag = _one_line(ancestor.get('tag') or ancestor.get('selector') or '', 40)
        element_id = _one_line(ancestor.get('id') or '', 40)
        if tag:
            names.append(f'{tag}#{element_id}' if element_id else tag)
    return ' < '.join(names[:6])


def _target_evidence(target) -> list:
    lines = []
    if target.css_stable or target.css:
        lines.append(f'  - selector: {target.css_stable or target.css}')
    if target.xpath:
        lines.append(f'  - xpath: {target.xpath}')
    own = target.text_own or target.text_normalized
    if own:
        lines.append(f'  - own text: "{_one_line(own, 120)}"')
    ancestry = _ancestry(target)
    if ancestry:
        lines.append(f'  - ancestry: {ancestry}')
    if target.aria_role or target.aria_name:
        lines.append(
            f'  - aria: {target.aria_role or "?"}'
            + (f' "{_one_line(target.aria_name, 80)}"' if target.aria_name else '')
        )
    if target.testid:
        lines.append(f'  - test id: {target.testid}')
    return lines


def _source_hints(targets) -> list:
    """`Source hint: <path> (via sourcemap)` — the packet-side derivation ONLY.

    This is what populated the old resolver's `signals.framework_file`
    (`identity.framework.file`, resolver_core.packet_target.parse_framework); the
    repo-existence check that made it class A evidence is gone with the resolver, so
    the hint is offered as a hint and nothing more.
    """
    lines, seen = [], set()
    for target in targets:
        hint = target.framework
        if hint is None or not hint.file or hint.file in seen:
            continue
        seen.add(hint.file)
        where = f'{hint.file}:{hint.line}' if hint.line else hint.file
        via = _one_line(hint.source, 40) or 'sourcemap'
        lines.append(f'Source hint: {where} (via {via})')
    return lines


def _intent_extras(entry) -> list:
    """The phase-1 capture upgrades, rendered when present and silent when absent:
    on-page duplicate discriminators, and the elements a region/draw scan captured."""
    intent = entry.intent if isinstance(entry.intent, dict) else {}
    lines = []
    duplicates = intent.get('duplicates')
    if isinstance(duplicates, list) and duplicates:
        lines.append(f'This looks like {len(duplicates)} similar element(s) on the page:')
        lines += [f'  - {_descriptor(d)}' for d in duplicates[:12]]
    elements = intent.get('elements')
    if isinstance(elements, list) and elements:
        lines.append(f'Elements under the mark ({len(elements)} captured):')
        lines += [f'  - {_descriptor(e)}' for e in elements[:12]]
    return lines


# Salience thresholds over the coverage pair a phase-2 region/draw client ships
# (`intent.elements_ranked[i]` = {label, box_coverage, self_coverage}, lockstep with the
# entry's targets, best fit first). WRAPPED means high on BOTH numbers — the box was drawn
# around this element. A CONTAINER covers essentially the whole box while the box covers
# almost none of it — `main` under every region ever drawn. The flat list that preceded
# this could not tell the two apart, which is how "change background to white" on a
# button once repainted the page container.
WRAP_MIN_COVERAGE = 0.5
CONTAINER_MIN_BOX = 0.95


def _ranked_coverage(entry, target_count: int) -> list:
    """The coverage rows, IF usable: region/draw mode, well-shaped, and in lockstep with
    the targets (same length). Anything less returns [] — today's flat rendering — because
    a half-usable ranking risks pinning the wrong salience to the wrong element."""
    if entry.mode not in (REGION, DRAWING):
        return []
    intent = entry.intent if isinstance(entry.intent, dict) else {}
    raw = intent.get('elements_ranked')
    if not isinstance(raw, list) or target_count == 0 or len(raw) != target_count:
        return []
    rows = []
    for item in raw:
        if not isinstance(item, dict):
            return []
        box, self_cov = item.get('box_coverage'), item.get('self_coverage')
        if isinstance(box, bool) or isinstance(self_cov, bool):
            return []
        if not isinstance(box, (int, float)) or not isinstance(self_cov, (int, float)):
            return []
        rows.append((float(box), float(self_cov)))
    return rows


def _salience_labels(rows: list) -> list:
    """One label per target, same order. The top-ranked wrapped element is the primary —
    the thing the box was drawn around; a later wrapped element is still under the box but
    was a worse fit, so it keeps the neutral label rather than a second 'primary'."""
    labels, primary_seen = [], False
    for box, self_cov in rows:
        if not primary_seen and box >= WRAP_MIN_COVERAGE and self_cov >= WRAP_MIN_COVERAGE:
            primary_seen = True
            labels.append(f'primary — the box wraps this element ({round(box * 100)}% of the box)')
        elif box >= CONTAINER_MIN_BOX and self_cov < WRAP_MIN_COVERAGE:
            labels.append('container (holds the whole box — context, not the target)')
        else:
            labels.append('also under the box')
    return labels


def _devtools_capture(entry) -> list:
    """The authored rule a DevTools capture read — the strongest evidence there is
    (greppable verbatim), now carried as evidence rather than enforced as a gate."""
    if entry.mode != DEVTOOLS:
        return []
    intent = entry.intent if isinstance(entry.intent, dict) else {}
    selector = intent.get('selector')
    if isinstance(selector, str) and selector.strip():
        return [f'Captured from DevTools, on the authored rule `{_one_line(selector, 160)}`.']
    return []


NOTE_ONLY = (
    'This mark is a note only: make no code change for it. Put the note in the pull request '
    'description under "Notes from the designer".'
)


def _scope(entry) -> list:
    """Whether the designer meant this one element or every one like it, when they said."""
    intent = entry.intent if isinstance(entry.intent, dict) else {}
    scope = intent.get('scope')
    if not isinstance(scope, dict):
        return []
    count = scope.get('sibling_count')
    count = count if isinstance(count, int) and not isinstance(count, bool) else 0
    if scope.get('applies_to') == 'all' and count > 1:
        return [f'Applies to: all {count} matching elements.']
    if scope.get('applies_to') == 'one' and count > 1:
        return [f'Applies to: only this element, not the other {count - 1} like it.']
    return []


def note_only(entry) -> bool:
    """The designer marked this as a note, not a change."""
    intent = entry.intent if isinstance(entry.intent, dict) else {}
    return intent.get('disposition') == 'note'


def _block(packet, entry, n: int, total: int, page: str) -> list:
    """One mark's evidence block. Everything read here is open payload — defensive."""
    where = page or entry.page_url or entry.page_path
    lines = [f'MARK {n} of {total} — {entry.mode}, on {where or "(page not captured)"}']
    note = (entry.note or '').strip()
    if note:
        lines.append(f'The designer wrote: "{_one_line(note, 500)}"')
    changes = extension_marks.change_lines(entry)
    if changes:
        lines.append(f'The measured change, in {extension_marks.UNITS}:')
        lines += [f'  - {c}' for c in changes]
    facts = extension_marks.measurement_lines(entry)
    if facts:
        lines.append(f'What the designer measured on the page ({extension_marks.UNITS}):')
        lines += [f'  - {f}' for f in facts]
    lines += _scope(entry)
    if note_only(entry):
        lines.append(NOTE_ONLY)
    lines += _devtools_capture(entry)
    targets = packet.entry_targets(entry)
    salience = _salience_labels(_ranked_coverage(entry, len(targets)))
    for i, target in enumerate(targets[:3]):
        evidence = _target_evidence(target)
        if evidence:
            tag = f' — {salience[i]}' if i < len(salience) else ''
            lines.append(f'Target evidence ({target.label()}){tag}:')
            lines += evidence
    lines += _intent_extras(entry)
    lines += _source_hints(targets)
    blind = extension_marks.blind_spots(entry, targets)
    if blind:
        lines.append('What the capture could NOT see:')
        lines += [f'  - {b}' for b in blind]
    return lines


def _fallback_block(n: int, total: int) -> list:
    """A mark whose payload defeated the renderer still SHIPS — minimally, with its key,
    so the agent can attempt it or report `could_not_place` against the right mark."""
    return [
        f'MARK {n} of {total} — the capture for this mark could not be rendered; work from '
        'the marks around it, or report it as could_not_place.',
    ]


#: How a mark's block names its key: the line a commit carries.
KEY_LINE = f'Commit trailer for this mark: {TRAILER_PREFIX} {{}}'


def compose(packet, pages: dict | None = None, default_page: str = '', *,
            rules: str = RULES, key_line: str = KEY_LINE) -> str:  # fmt: skip
    """The whole objective: header, one evidence block per ACTIVE mark, standing rules.

    `pages` maps `id(entry)` -> the path/url the mark was made on (the arc builds it
    from the build's own routes, keyed by identity for the same reason `_page_by_entry`
    is); `default_page` is the fallback when a mark's page is unknown; `rules` closes it and
    `key_line` ends each block with the mark's key.
    """
    pages = pages or {}
    active = {id(e) for e in packet.active_entries()}
    marks = [
        (entry_ref(entry.entry_id, i), entry)
        for i, entry in enumerate(packet.entries)
        if id(entry) in active
    ]
    total = len(marks)
    seen_pages = []
    for _ref, entry in marks:
        page = pages.get(id(entry)) or entry.page_url or entry.page_path or default_page
        if page and page not in seen_pages:
            seen_pages.append(page)
    where = (
        seen_pages[0]
        if len(seen_pages) == 1
        else f'{len(seen_pages)} pages of one site'
        if seen_pages
        else 'a page'
    )
    plural = '' if total == 1 else 's'
    lines = [
        f'Make {total} change{plural} a designer marked directly on {where}.',
        'Each MARK below is the evidence captured in the browser for one change. You have '
        'the repository: find the code each mark points at and make that change.',
        '',
    ]
    for n, (ref, entry) in enumerate(marks, start=1):
        try:
            block = _block(
                packet,
                entry,
                n,
                total,
                pages.get(id(entry)) or entry.page_url or entry.page_path or default_page,
            )
        except Exception:
            block = _fallback_block(n, total)
        lines += block + [key_line.format(ref), '']
    lines.append(rules)
    return '\n'.join(lines)
