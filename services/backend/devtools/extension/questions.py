"""Ask-back, under the hard rule (plan §8.4). Picture-based multiple choice or nothing.

THE HARD RULE: **the designer has left.** Tab closed, laptop shut, on a phone at lunch.
So the agent may only ask questions answerable **from the packet's own artifacts** — a
crop it already captured, shown as one of two or three choices. Never "hover it and tell
me"; never free-text "which component is this?".

That rule is enforced STRUCTURALLY, not by prompt discipline. A question is built here or
it is not built at all, `ExtensionQuestion` has no free-text column, and every option must
carry a `preview` pointing at an asset the packet actually contains. Two options whose
previews are the same picture are refused for the same reason free text is: a designer
looking at two identical crops cannot answer, and an unanswerable question parked forever
is worse than a skipped change, which at least gets reported.

Deliverability comes FIRST and is a capability question, not a content question. The
client declares `capabilities[]`; `answer_questions` is not among the three it declares
today (`devtools_diff`, `recapture`, `region`). An install that cannot receive a question
must never be parked on one — plan §8.3, never block the whole build — so it degrades to
"skip the change and report the candidates in the PR body".

The shape is `plans_core`'s, extended, NOT a new one: `{id, text, options: [{id, label,
recommended, evidence}]}` plus a `preview` per option. Duplicate ids are refused rather
than deduplicated, because the answers map BY id and two questions called q1 silently
answer the wrong one.
"""

from ..models import ExtensionQuestion

# The capability an install must declare before a question can be delivered to it. Absent
# from the client's list today — that is the point of checking rather than assuming.
ANSWER_CAPABILITY = 'answer_questions'
# plans_core's own bounds. Two is a choice; one is a statement, and six is a form.
MIN_OPTIONS = 2
MAX_OPTIONS = 5

NO_CAPABILITY = (
    'This install cannot receive questions (it does not declare the '
    f'"{ANSWER_CAPABILITY}" capability), so there was nobody to ask.'
)
NO_ARTIFACT = (
    'The capture carries no picture that tells the possible answers apart, and the '
    'designer has already left the page — so there was no question that could honestly '
    'be asked.'
)


def can_deliver(packet: dict) -> bool:
    """Does THIS install accept questions? Read off the packet, never assumed."""
    capabilities = packet.get('capabilities')
    return isinstance(capabilities, list) and ANSWER_CAPABILITY in capabilities


def _assets(packet: dict) -> dict:
    out = {}
    for asset in packet.get('assets') or []:
        if isinstance(asset, dict) and asset.get('asset_id'):
            out[str(asset['asset_id'])] = asset
    return out


def _preview(target, assets: dict) -> dict | None:
    """An option's picture, or None when the packet cannot supply one.

    The asset must be one the packet ACTUALLY carries: an option pointing at an asset id
    nothing uploaded renders as a broken image in a notification, which is the same as no
    question at all."""
    asset_id = target.crop_asset_id
    if not asset_id or asset_id not in assets:
        return None
    geometry = target.raw.get('geometry') if isinstance(target.raw, dict) else None
    rect = geometry.get('rect') if isinstance(geometry, dict) else None
    return {
        'asset_id': asset_id,
        'kind': str(assets[asset_id].get('role') or 'crop'),
        'target_id': target.target_id,
        'rect': rect if isinstance(rect, dict) else None,
    }


def _evidence(target, resolution) -> str:
    """What the resolver had to say about this option, in one line the designer can read
    without opening a repo. Never the deciding factor — the picture is."""
    for candidate in resolution.verdict.candidates:
        if candidate.location.path:
            return f'{candidate.location.path}:{candidate.location.line} — {candidate.why}'[:300]
    return (target.text_own or target.label())[:300]


def build_question(packet, entry, resolution, question_id: str) -> tuple:
    """(payload, '') or (None, reason). PURE — no DB, no clock, no model.

    Options are the entry's own targets, because those are the things the packet has
    pictures of. A mark that named one element has nothing to choose BETWEEN and is
    reported rather than asked; that is not a gap, it is the hard rule biting."""
    assets = _assets(packet.raw if hasattr(packet, 'raw') else {})
    options, seen_previews = [], set()
    for target in packet.entry_targets(entry)[:MAX_OPTIONS]:
        preview = _preview(target, assets)
        if preview is None:
            continue
        # Two options showing the SAME picture are two options the designer cannot tell
        # apart. Refused for the same reason free text is refused.
        fingerprint = (preview['asset_id'], str(preview['rect']))
        if fingerprint in seen_previews:
            continue
        seen_previews.add(fingerprint)
        options.append(
            {
                'id': f'o{len(options) + 1}',
                'label': (target.text_own or target.label())[:120],
                'recommended': False,
                'evidence': _evidence(target, resolution),
                'preview': preview,
            }
        )
    if len(options) < MIN_OPTIONS:
        return None, NO_ARTIFACT
    note = (entry.note or '').strip()
    text = f'Which of these did you mean{f" when you wrote “{note[:80]}”" if note else ""}?'
    return {'id': question_id, 'text': text, 'options': options}, ''


def open_question(build, entry, resolution, route_id: str) -> ExtensionQuestion:
    """Persist the gate park — or the honest refusal to park.

    An UNDELIVERABLE row is still a row. A question that was never asked, with the reason
    it could not be, is exactly what the PR body has to say; dropping it would leave the
    reviewer with a change that silently did not happen."""
    from resolver_core import parse_packet

    packet = parse_packet(build.packet)
    question_id = f'q_{entry.entry_id or route_id}'[:64]
    if not can_deliver(build.packet):
        payload, reason = None, NO_CAPABILITY
    else:
        payload, reason = build_question(packet, entry, resolution, question_id)
    return ExtensionQuestion.objects.create(
        build=build,
        entry_id=entry.entry_id,
        route_id=route_id,
        question_id=question_id,
        text=payload['text'] if payload else '',
        options=payload['options'] if payload else [],
        status=(
            ExtensionQuestion.Status.OPEN if payload else ExtensionQuestion.Status.UNDELIVERABLE
        ),
        undeliverable_reason='' if payload else reason,
    )
