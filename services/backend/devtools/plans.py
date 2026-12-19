"""The cloud plan store (CHAT_MODES_V1_PLAN §5–§7) — ROW-canonical, ONE accessor.

The Django twin of `services/orchestrator/plans/__init__.py`. Same accessor names, same returned
shape, same `revision` semantics — and one deliberate, load-bearing difference:

  local  : the FILE in the customer's repo is canonical; the row is a warm fallback;
           saves are last-write-wins with a read-compare-write guard against the user's
           own editor.
  cloud  : the ROW is canonical, NOTHING is materialized, and saves are guarded by an
           INTEGER REVISION because the second writer here is another PERSON, not another
           editor window.

That difference is why `write_plan` raises `PlanConflict` on a stale `base_revision` instead
of merging or forcing. §6 is explicit: no force flag. The conflict carries the CURRENT plan
so the pane can say "Plan changed by <name> — reload" and rehydrate from the same response
rather than making a second request to find out what it lost to.

`degraded` is ALWAYS False and `path` ALWAYS None on this plane. They are in the payload
because one frontend serves both planes (§6: the local schema was authored as this model's
mirror from day 0a), not because anything here can degrade — a row read either works or
raises, and there is no filesystem in the story at all.

The fence parsing lives in `plans_core`, shared with the local plane and pinned against it
by devtools.tests.test_chat_modes_twin.PlansCoreTwinTest.
"""

from django.db import transaction
from django.utils import timezone

import plans_core

from .models import DevToolsPlan


class PlanConflict(Exception):
    """A write lost a race. Carries the CURRENT plan payload so the caller can answer 409
    with the bytes to reload FROM, plus a `reason` the pane branches its wording on."""

    def __init__(self, current: dict, reason: str = 'stale_revision'):
        super().__init__('The plan changed since it was loaded.')
        self.current = current
        self.reason = reason


def _who(user) -> str:
    """The name a 409 says. Email over username because that IS the identity on this plane
    (migration 0089), and '' rather than 'None' when there is nobody — the pane renders
    "changed somewhere else" instead of naming a ghost."""
    if user is None:
        return ''
    return (getattr(user, 'email', '') or getattr(user, 'username', '') or '').strip()


def plan_payload(plan: DevToolsPlan) -> dict:
    """The ONE plan shape every cloud plan route answers with — GET, PUT, restore, AND the
    409 body that carries the current bytes. Field names are the LOCAL plane's field names,
    byte-for-byte, because one pane parses both (`web.py::_plan_payload`).

    `degraded`/`degraded_reason`/`path` are the parity fields: constant here, never guessed
    at by the client."""
    return {
        'message_id': plan.message_id,
        'title': plan.title,
        'content': plan.content,
        'revision': plan.revision,
        'path': None,  # row-canonical plane: nothing is ever materialized
        'degraded': False,  # ...so nothing can degrade
        'degraded_reason': None,
        'built': plan.built_at is not None,
        # Cloud-only, additive: the local pane ignores an extra key, and without it a 409
        # cannot say WHO. §6: 'Plan changed by X — reload'.
        'updated_by': _who(plan.updated_by),
    }


def read_plan(project, message_id: str) -> DevToolsPlan | None:
    """The plan for one assistant message in this project, or None.

    Project-scoped in the QUERY, not by a check afterwards: a plan id is a message uuid the
    caller supplies, and looking it up unscoped first would let one workspace confirm the
    existence of another's plan by the shape of the error."""
    return (
        DevToolsPlan.objects.select_related('updated_by')
        .filter(project=project, message_id=str(message_id or ''))
        .first()
    )


def create_plan(
    project, conversation, *, message_id: str, title: str, content: str
) -> DevToolsPlan:
    """Materialize a plan AFTER the plan turn has ended — the PLATFORM writing it, never the
    model (§5).

    Idempotent on `message_id` (the 1:1 key): a re-delivered done frame returns the existing
    plan rather than resetting a document someone has since edited."""
    existing = read_plan(project, message_id)
    if existing is not None:
        return existing
    return DevToolsPlan.objects.create(
        message_id=str(message_id),
        project=project,
        conversation=conversation,
        title=(title or '').strip()[:200],
        content=content,
        revision=1,
    )


def write_plan(
    project, message_id: str, content: str, *, base_revision: int, user=None
) -> DevToolsPlan:
    """The pane's Save — `revision += 1` exactly once, under a row lock.

    THE CLOUD CONFLICT CONTRACT (§6). `base_revision` is the revision the pane loaded. If it
    is not the row's current revision, someone else saved in between and this write is
    REFUSED with `PlanConflict` carrying their bytes and their name. There is no force flag,
    because "overwrite my teammate anyway" is authority nobody granted and the fix for every
    conflict is the same reload.

    `select_for_update` is what makes the check mean anything: without it two simultaneous
    saves both read revision 4, both pass, and the later one silently wins — the exact
    clobber the revision counter exists to prevent.

    A plan whose `built_at` is set is still editable ON PURPOSE. The tickets captured what
    they captured — that is precisely why Build snapshots `built_content` — so refusing the
    edit would protect nothing and would strand the document the user keeps working in.

    Raises DevToolsPlan.DoesNotExist when there is no such plan.
    """
    with transaction.atomic():
        # `of=('self',)` because `updated_by` is nullable: select_related turns it into a
        # LEFT OUTER JOIN, and Postgres refuses FOR UPDATE on the nullable side of one.
        # The lock belongs on the plan row anyway — the same reason next_job's claim uses it.
        plan = (
            DevToolsPlan.objects.select_for_update(of=('self',))
            .select_related('updated_by')
            .get(project=project, message_id=str(message_id or ''))
        )
        if int(base_revision) != plan.revision:
            raise PlanConflict(plan_payload(plan), 'stale_revision')
        plan.content = content
        plan.revision = plan.revision + 1
        plan.updated_by = user
        plan.save(update_fields=['content', 'revision', 'updated_by', 'updated_at'])
    plan.refresh_from_db()
    return plan


def stamp_built(project, message_id: str, revision: int) -> DevToolsPlan | None:
    """Win the Build race and SNAPSHOT the approved bytes — or return None (§7).

    Two things happen in one atomic, row-locked step, and they must not be separable:

      1. `built_at` moves only while it is still NULL and the plan is still at `revision`.
         The DB decides the race, so a second viewer's Build press loses cleanly and the
         caller turns the None into a 409 naming the tickets the winner created — never a
         second silent batch off the same plan.
      2. `built_content` / `built_revision` FREEZE the bytes that were just approved. This is
         council precondition #3: the plan stays editable afterwards, so the runner must be
         handed the approved bytes, not whatever the document has drifted to by claim time.
         Snapshotting anywhere else would leave a window in which an edit lands between the
         stamp and the copy — and the bytes that got executed would be nobody's decision.

    A None is deliberately not self-describing — re-read the plan to tell "already built"
    (`built_at` set) from "your revision is stale".
    """
    with transaction.atomic():
        plan = DevToolsPlan.objects.select_for_update().get(
            project=project, message_id=str(message_id or '')
        )
        if plan.built_at is not None or plan.revision != int(revision):
            return None
        plan.built_at = timezone.now()
        plan.built_content = plan.content
        plan.built_revision = plan.revision
        plan.save(update_fields=['built_at', 'built_content', 'built_revision', 'updated_at'])
    return plan


def release_built(project, message_id: str) -> bool:
    """Hand the Build stamp BACK — the compensating half of `stamp_built`, and the twin of
    orchestrator/plans.release_built (§7).

    Build stamps BEFORE it creates tickets, and that ordering is not negotiable: it is the
    only thing that makes two simultaneous presses produce one batch. But the stamp commits
    in its own transaction and the tickets are created in another, so anything that raises
    in between — a cross-lane prerequisite (422), an unresolved intra-batch symbol (400), an
    id-allocation failure — used to leave `built_at` set with ZERO tickets behind it. Every
    retry then answered "This plan has already been built" and listed no tickets, and there
    was no way out of it from the UI: the plan was permanently unbuildable.

    The local plane grew this compensation; the cloud plane did not, and the review-sweep
    over PR #451 found the asymmetry. Guarded on `built_at IS NOT NULL` so a double release
    is a no-op rather than a reopened race, and the caller checks that the plan produced no
    tickets before calling — releasing while a PARTIAL batch exists would let a retry create
    a second overlapping set, which is worse than the stamp it clears.

    The snapshot is cleared with the stamp: a `built_revision` without a `built_at` would let
    a stray ticket claim provenance for a Build that was rolled back."""
    with transaction.atomic():
        plan = (
            DevToolsPlan.objects.select_for_update()
            .filter(project=project, message_id=str(message_id or ''))
            .first()
        )
        if plan is None or plan.built_at is None:
            return False
        plan.built_at = None
        plan.built_content = ''
        plan.built_revision = None
        plan.save(update_fields=['built_at', 'built_content', 'built_revision', 'updated_at'])
    return True


def approved_bytes(plan: DevToolsPlan, built_from_revision) -> str:
    """The bytes a ticket stamped `built_from_revision` is allowed to be run against, or ''.

    The provenance check, in one place, for the claim path (§7). It returns '' — rather than
    the current content — whenever the pairing does not hold, because falling back to "the
    plan as it stands now" is precisely the failure this exists to prevent: the runner would
    execute post-approval edits nobody blessed, and nothing downstream could tell.

    Callers log the mismatch LOUDLY and ship no plan block at all. Silence is not an option;
    substitution is not an option either.
    """
    if plan is None or built_from_revision is None:
        return ''
    if plan.built_revision is None or int(plan.built_revision) != int(built_from_revision):
        return ''
    return plan.built_content or ''


# ── the transcript fold (§4's answered-marker), cloud twin ───────────────────
#
# Twinned with orchestrator/chat.py's `_render_questions` / `_render_answers` /
# `_settle_questions` — devtools.tests.test_chat_modes_twin.FoldTwinTest asserts BYTE equality against
# that implementation, because the two planes fold the same protocol for the same model and
# a wording drift here is a re-ask there.


def render_questions(questions: list[dict]) -> str:
    """The ask, as text the model reads back as its own — not as JSON it might imitate."""
    from .api import QUESTIONS_FOLD_HEADER

    lines = [QUESTIONS_FOLD_HEADER]
    for i, q in enumerate(questions, 1):
        several = ' (any number may be chosen)' if q.get('multi') else ''
        lines.append(f'{i}. ({q["id"]}) {q["text"]}{several}')
        for o in q['options']:
            why = f' (evidence: {o["evidence"]})' if o['evidence'] else ''
            badge = f' — recommended{why}' if o['recommended'] else ''
            lines.append(f'   {o["id"]}) {o["label"]}{badge}')
    return '\n'.join(lines)


def _chosen(q: dict | None, oid: str) -> str:
    opt = next((o for o in (q['options'] if q else []) if o['id'] == oid), None)
    return f'{opt["label"]}  [option {oid}]' if opt is not None else f'option {oid}'


def render_answers(questions: list[dict], answers: list[dict]) -> str:
    """What the user chose, resolved against the questions it answers — labels, not ids.

    Every asked question appears exactly once, INCLUDING the ones no answer covered: an
    unanswered question that simply vanished from the fold is indistinguishable from one that
    was never asked, and the model would ask it again."""
    from .api import ANSWERS_FOLD_BLOCK

    by_id = {q['id']: q for q in questions}
    answered = {a['id'] for a in answers}
    lines = []
    for a in answers:
        q = by_id.get(a['id'])
        asked = q['text'] if q is not None else '(question no longer in this conversation)'
        if a['other']:
            chose = f'in their own words: "{a["other"]}"'
        elif a['option']:
            chose = '; '.join(_chosen(q, oid) for oid in a.get('options') or [a['option']])
        else:
            chose = 'SKIPPED — no answer given.'
        lines.append(f'- ({a["id"]}) {asked} -> {chose}')
    for q in questions:
        if q['id'] not in answered:
            lines.append(f'- ({q["id"]}) {q["text"]} -> SKIPPED — no answer given.')
    return ANSWERS_FOLD_BLOCK.format(answers='\n'.join(lines))


def settle_questions(msgs: list[dict]) -> None:
    """Rewrite a folded transcript's questions/answers fences into readable text and mark
    every ask SETTLED once its reply arrived — §4's answered-marker, IN PLACE on `msgs`.

    This is the whole re-ask guard, and it is why nothing is parked: the refold is stateless,
    so the ONLY thing stopping the model from re-asking is what the transcript says. Pairing
    is by ADJACENCY, exactly as the client's fold-back renders it.

    Applied to EVERY turn, not only plan turns — an ordinary follow-up in the same
    conversation would otherwise read raw JSON. A conversation with no fences is untouched,
    so a mode-less turn folds byte-identically to before plans existed.

    Content that is already a content-BLOCK LIST (an attachment turn) is skipped: those
    blocks are this turn's own message and cannot contain a settled ask.
    """
    from .api import UNANSWERED_FOLD_NOTE

    pending: list[dict] | None = None
    for m in msgs:
        content = m.get('content')
        if not isinstance(content, str):
            continue
        if m['role'] != 'user':
            payload, _ = plans_core.parse_questions_fence(content)
            if payload is None:
                continue
            pending = payload['questions']
            m['content'] = plans_core.substitute_fence(
                content, plans_core.QUESTIONS_TAG, render_questions(pending)
            )
            continue
        payload, _ = plans_core.parse_answers_fence(content)
        if payload is not None:
            m['content'] = plans_core.substitute_fence(
                content, plans_core.ANSWERS_TAG, render_answers(pending or [], payload['answers'])
            )
        elif pending is not None:
            m['content'] = f'{content}\n\n{UNANSWERED_FOLD_NOTE}'
        pending = None


def plan_substitutions(project, conversation) -> dict[str, str]:
    """{the stored assistant message : that plan's CURRENT bytes} for every plan in this
    conversation — the fold-time substitution map (§5, slice 0b's cloud twin).

    A later turn must reason about the plan the user is LOOKING at, not the draft the model
    first wrote. The transcript still holds that draft, so the fold SUBSTITUTES it and never
    appends: two conflicting plans in one context is the documented "bigger context hurts"
    failure, and the model would have no way to know which one the human blessed.

    Best-effort by construction — a plan the user emptied falls through to the original
    message rather than blanking a turn.
    """
    from .models import DevToolsMessage

    subs: dict[str, str] = {}
    plans = DevToolsPlan.objects.filter(project=project, conversation=conversation)
    for plan in plans:
        content = (plan.content or '').strip()
        if not content:
            continue
        msg = DevToolsMessage.objects.filter(id=plan.message_id, conversation=conversation).first()
        original = (msg.content if msg is not None else '') or ''
        if original and original != content:
            subs[original] = content
    return subs
