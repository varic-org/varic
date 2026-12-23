"""One mark, in a sentence. A LEAF module: imports nothing from this family.

Both the ticket the runner executes and the PR body a human reads describe the same mark,
and they must not describe it differently — a ticket that says "padding 16 → 24" beside a
PR body that says "spacing tweak" is two accounts of one change and a reviewer has to
guess which one the diff implements.

Everything here reads the packet's OPEN payload, so every access is defensive: a mode this
backend has never met still produces a sentence, because a capture mode ships on Chrome
Web Store timescales and the backend must not wait for it.
"""

# OQ-4: measurements are CSS pixels and the packet says so. The unit is stated wherever a
# number is, because the same "24" is right for the code and wrong against a Figma export
# at 90% zoom or on a 2× display.
UNITS = 'css-px'


def _declarations(intent: dict) -> list:
    """AUTHORED declarations first — the resolver has to find `padding` in source, not the
    four longhands the browser expanded it into, which appear nowhere in the code."""
    authored = intent.get('declarations')
    if isinstance(authored, list) and authored:
        return [d for d in authored if isinstance(d, dict)]
    effective = intent.get('effective')
    return [d for d in effective if isinstance(d, dict)] if isinstance(effective, list) else []


def _first_value(declaration: dict, names: tuple):
    """The first of `names` the declaration actually ANSWERS with.

    Was `.get('value', .get('after', .get('to')))`, which has two faults in one line: every
    default is evaluated eagerly whether or not it is wanted, and a default only fires on a
    MISSING key — so a client sending `value: null` beside a real `to` got `None` instead of
    the answer it had sent, printed straight into the ticket.
    """
    for name in names:
        found = declaration.get(name)
        if found not in (None, ''):
            return found
    return None


def _named(prop: str, side) -> str:
    """A spacing property with the one side the designer changed, when it was one side."""
    side = str(side or '').strip()
    return f'{prop} ({side} side only)' if prop and side and side != 'all' else prop


def change_lines(entry) -> list:
    """['padding: 16px → 24px', …]. Empty when the mark carries no style diff."""
    intent = entry.intent if isinstance(entry.intent, dict) else {}
    if intent.get('reverted'):
        # The tombstone (devtoolsEntry.ts): the designer put the value BACK. A change here
        # would edit code the designer deliberately un-edited.
        return []
    lines = []
    for declaration in _declarations(intent):
        prop = declaration.get('property') or declaration.get('name') or ''
        # The client emits {property, from, to, kind} (devtoolsEntry.ts -> diff.authored).
        # Reading only value/after/before printed "margin-bottom: None" into tickets and PR
        # bodies — a change with no values in it, which is not an instruction.
        after = _first_value(declaration, ('value', 'after', 'to'))
        before = _first_value(declaration, ('before', 'from'))
        if not prop:
            continue
        prop = _named(prop, declaration.get('side'))
        # A DELETION IS NOT A MISSING VALUE, and the client says which is which rather than
        # leaving it to be inferred: `declarationDiff.ts:46` emits
        # `{kind: 'removed', from, to: ''}`, its interface comment reading "Empty string on
        # `removed`". Read as "no new value" it was dropped entirely — so a designer who
        # deleted `gap` and edited `padding` in one rule shipped a ticket mentioning only
        # the padding, with the mark still stamped APPLIED. It hid because the `summary`
        # fallback fires only `if not lines`: the surviving `changed` declaration keeps the
        # list non-empty, so the recovery never runs for the mixed entry that matters.
        # Phrased as the client phrases it (`declarationDiff.ts:67`) so the ticket, the PR
        # body and the designer's own DevTools panel all say the same thing.
        if str(declaration.get('kind') or '').strip() == 'removed':
            was = f' (was {before})' if before not in (None, '') else ''
            lines.append(f'{prop}: remove this declaration{was}')
            continue
        # NO NEW VALUE, NO INSTRUCTION. The guard above covered a declaration missing SOME
        # of its keys and not one missing all of them, so `{'property': 'padding'}` still
        # reached the coding agent as `padding: None` — and `None` is not a CSS value, so
        # the agent either refuses (the ticket blocks) or guesses. Falling through leaves
        # the mark to the `summary`/intent paths below, which is where a declaration that
        # says nothing belongs. The pick/measure branch has always guarded this way.
        if after in (None, ''):
            continue
        if before not in (None, ''):
            lines.append(f'{prop}: {before} → {after}')
        else:
            lines.append(f'{prop}: {after}')
    summary = intent.get('summary')
    if not lines and isinstance(summary, list):
        lines = [str(s) for s in summary if s]

    # A PICK carries its change on the intent itself, not in a declaration list, and it was
    # not read here at all — so a text edit reached the coding agent as "element mark e_1"
    # with no before/after anywhere in the ticket. The agent correctly REFUSED rather than
    # inventing the new copy, and the ticket blocked. `pickEntry.ts` emits exactly two
    # shapes: {kind:'text', from, to} and {kind:'style', property, side?, from, to, delta}.
    if not lines:
        kind = intent.get('kind')
        before, after = intent.get('from'), intent.get('to')
        if kind == 'text' and after not in (None, ''):
            # Quoted, because whitespace at either end is part of the change.
            lines.append(f'text: “{before}” → “{after}”')
        elif kind == 'style':
            prop = intent.get('property') or ''
            named = _named(prop, intent.get('side'))
            if named and after not in (None, ''):
                lines.append(
                    f'{named}: {before} → {after}'
                    if before not in (None, '')
                    else f'{named}: {after}'
                )
        # A measurement's intent puts the same pair under `should_be`.
        should_be = intent.get('should_be')
        if not lines and isinstance(should_be, dict):
            prop = should_be.get('property') or 'measurement'
            lines.append(f'{prop}: {should_be.get("from")} → {should_be.get("to")}')
    return lines


def measurement_lines(entry) -> list:
    """The measured FACTS a measure/draw mark carries — distances, spans, sizes.

    `change_lines` says what should CHANGE (`should_be`, a style diff); these say what the
    designer SAW: the numbers the measure tools and the draw ink computed on the page. The
    old resolver received the whole intent blob and the coding agent received none of it —
    so an arrow drawn across a 432px gap reached the agent as prose with the 432 missing.
    Client shapes: capture/measureMarks.ts (size/gap/inset) and capture/inkMarks.ts
    (arrow/pen/rect); read defensively — the payload is open."""
    intent = entry.intent if isinstance(entry.intent, dict) else {}
    lines = []
    for mark in intent.get('marks') or []:
        if not isinstance(mark, dict):
            continue
        kind = str(mark.get('kind') or '')
        label = str(mark.get('label') or '').strip()
        axis = {'x': 'horizontal', 'y': 'vertical'}.get(mark.get('axis') or '', '')
        if kind == 'gap' and mark.get('distance') is not None:
            ends = ' and '.join(str(e) for e in (mark.get('from'), mark.get('to')) if e)
            lines.append(
                f'measured gap: {mark.get("distance")}px{f" {axis}" if axis else ""}'
                + (f' between {ends}' if ends else '')
            )
        elif kind == 'size':
            what = str(mark.get('selector') or '').strip()
            lines.append(f'measured size: {label or "?"}' + (f' of {what}' if what else ''))
        elif kind == 'inset' and label:
            outer, inner = mark.get('outer'), mark.get('inner')
            pair = f' ({inner} inside {outer})' if inner and outer else ''
            lines.append(f'measured insets: {label}{pair}')
        elif kind == 'arrow' and mark.get('span') is not None:
            lines.append(f'arrow drawn across {mark.get("span")}px{f" {axis}" if axis else ""}')
        elif kind == 'rect' and label:
            lines.append(f'box drawn over an area of {label}')
        elif kind == 'pen':
            lines.append('freehand stroke (see the screenshot)')
        elif label:
            lines.append(label)
    return lines[:6]


def describe(entry) -> str:
    """The mark as one line, for a ticket title, a commit subject or a PR bullet."""
    note = (entry.note or '').strip()
    lines = change_lines(entry)
    if lines:
        head = '; '.join(lines[:3])
        return f'{head} ({UNITS})' + (f' — “{note[:80]}”' if note else '')
    if note:
        return note[:160]
    # A NAME THIS MARK MAY NOT HAVE. `entry_id` is `''` for every mark whose client sent no
    # usable id (`resolver_core.packet.as_str`) — exactly the marks the canonical-ref work
    # was about — so this printed the identity-free `'element mark '` as a ticket title, a
    # commit subject and a PR bullet. The name those marks DO have is their `entry_ref`, and
    # this module cannot reach it: the ref needs the entry's POSITION, and this is a leaf
    # that imports nothing from the family. So it names what the mark itself carries. The
    # PAGE is the disambiguator a designer can actually place — two nameless marks in one
    # pull request are otherwise the same string.
    name = (entry.entry_id or '').strip()
    if name:
        return f'{entry.mode} mark {name}'
    page = (getattr(entry, 'page_path', '') or '').strip()
    return f'{entry.mode} mark on {page}' if page else f'{entry.mode} mark'


def skip_reason(resolution, bands: str, page: str = '') -> str:
    """Why this mark did not become code, in words the pull request can print.

    LIVES HERE because it is one mark in a sentence, which is this module’s whole job —
    and because `extension_arc` is at its file-size ceiling and a sentence about a mark is
    exactly the kind of thing that belongs in a leaf rather than in the policy module. The
    POLICY it reports on (which bands are applied) still lives in the arc; this only puts
    the arc’s decision into words.

    Written from the RESOLUTION, not from the install's capabilities. The old reason said
    "this install cannot receive questions", which is a fact about the client and told a
    designer nothing about their own mark; the evidence the resolver actually found does.

    IT NAMES THE PAGE, and that is not decoration. A build spans several pages of one
    origin, so on a shared component the page is the only thing that pins WHICH instance
    the designer meant — the same argument `_one_mark` makes for a queued change. That fact
    used to live on the question row, which nothing creates any more, so without this a
    two-page build reports two skips a reviewer cannot tell apart.
    """
    band = resolution.assessment.evidence_class
    if resolution.verdict.refused:
        why = (
            resolution.verdict.refusal_reason or 'Varic could not identify the code for this mark.'
        )
    elif resolution.applies:
        # It COULD have been made — the step's band setting is what declined it, and the
        # corpus has to record the setting rather than imply the evidence was weak.
        why = f'Applied bands were limited to {bands}, so this class {band} change was not made.'
    else:
        found = [str(r).strip() for r in (resolution.assessment.reasons or []) if str(r).strip()]
        why = (
            f'The evidence was class {band}: ' + '; '.join(found) + '.'
            if found
            else f'The evidence was class {band} — not strong enough to change code unasked.'
        )
    # ONE exit, so the page cannot be dropped by whichever branch someone edits next. It
    # was: the refusal branch returned early and a refused mark lost its page silently.
    return f'{why} Marked on {page}.' if page else why


def blind_spots(entry, targets) -> list:
    """What the capture could NOT see. The reviewer cannot see the designer's screen, so
    an unread stylesheet or a truncated blast radius has to travel with the change.

    NOTE ON `caveats`: the DevTools client stamps `captureVerdict.caveats` onto every
    entry it produces (`captureRun.ts`), so they are read straight off the intent. The
    Pick/Measure paths carry no such list, which is why the same facts are ALSO derived
    below from fields every packet really does carry, and why the standing limits of the
    instrument are stated once in the PR header (`extension_pr.compose`) rather than
    depending on a client having sent them.
    """
    intent = entry.intent if isinstance(entry.intent, dict) else {}
    out = [str(c) for c in intent.get('caveats') or [] if c]

    scope = intent.get('scope') if isinstance(intent.get('scope'), dict) else {}
    if scope.get('truncated'):
        out.append(
            f'The blast radius was truncated: {scope.get("captured_count")} of '
            f'{scope.get("matched_count")} matching elements were captured.'
        )
    if scope.get('dropped'):
        out.append(f'{scope["dropped"]} matching element(s) were dropped from the capture.')
    if scope.get('unqueryable'):
        out.append('Some matching elements could not be queried at all.')

    unreadable = sum(1 for t in targets for rule in t.matched_rules if not rule.readable)
    if unreadable:
        out.append(
            f'{unreadable} matched stylesheet rule(s) could not be read (cross-origin), '
            'so the authored source of this value may not be what the capture saw.'
        )
    if any(t.text_truncated for t in targets):
        out.append('An element’s text was truncated at the capture cap.')
    return out
