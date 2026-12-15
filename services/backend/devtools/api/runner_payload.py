"""What a claimed job carries: files, title, plan block, app env.

Lifted verbatim out of `api.py`, which re-exports everything defined here. Shared
names are read as `api.<name>` - one address per helper, and never a by-value
import, so a test that patches it on `devtools.api` reaches the real call site.
"""

# The shared, storage-free plan layer (fences + the runner handoff block). Imported under an
# underscore alias at module scope because the module-level constants below are built from
# it; the function-local `import plans_core` calls further down predate this and still read
# fine as local imports.
import re

import plans_core as _plans_core

from .. import api, branch_naming, issue_keys
from ..models import DevToolsTicket, ProjectCredential, ProjectRulebook, RunSession

_FILE_PATH_PATTERN = re.compile(r'[\w./-]+\.(?:py|tsx|ts|jsx|js|md|css|html|json|yml|yaml)\b')
# Cut whole URLs out before hunting for file paths — see `_ticket_target_files`. Kept as its
# own pattern rather than folded into the one above because that one is re-exported through
# `api.py` and read by other callers; this is a pre-filter, not a change to what a path IS.
_URL_PATTERN = re.compile(r'\b[a-zA-Z][\w+.-]*://\S+')


def _ticket_target_files(ticket) -> set[str]:
    """Regex-extract file paths named in a ticket's what_to_do + acceptance_criteria.

    Returns a (possibly empty) set of path strings. `ticket` may be a DevToolsTicket
    or any object exposing .what_to_do / .acceptance_criteria.

    A PAGE is not a repo file, and pages reach this text: extension tickets carry
    `MARKED ON: <page>`. Both shapes a page arrives in are removed before the scan, and it
    takes both because each defeats the other's guard:

      * WHOLE URLS are cut out first. `:` is absent from the path class, so the pattern
        never sees a URL whole — it resumes *after* each colon. Without a port that yields
        `//demo.acme.com/pricing.html`, which a leading-slash rule catches; WITH one the
        colon lands later and it yields `8899/demo.html`, which has no leading slash and
        reads exactly like a repo path. A real build against this project's own fixture
        site (`http://localhost:8899/demo.html`) produced that, so the leading-slash rule
        alone was not enough — and any non-default port in production does the same.
      * A LEADING SLASH is then dropped, for `page_of`'s `page_path` fallback
        (`/pricing.html`), which carries no scheme for the first rule to find.

    Left in, either made every ticket cut from one page claim the same phantom file, so
    `_select_disjoint_file_subset` dropped all but the first and the build shipped one
    runner Run — one pull request — per mark, which is the batching `queue_step` groups by
    file specifically to prevent. Repo paths here are always checkout-relative (the
    resolver emits nothing else), so neither rule can eat a real one.
    """
    parts = [getattr(ticket, 'what_to_do', '') or '']
    ac = getattr(ticket, 'acceptance_criteria', None) or []
    parts.extend(str(c) for c in ac)
    blob = _URL_PATTERN.sub(' ', '\n'.join(parts))
    found = (m.group(0) for m in _FILE_PATH_PATTERN.finditer(blob))
    return {path for path in found if not path.startswith('/')}


def _select_disjoint_file_subset(tickets: list) -> list:
    """Greedily keep tickets whose target-file sets don't overlap any already-kept
    ticket. Empty-file-set tickets never conflict. Caller passes tickets in claim
    order (id-ascending); skipped tickets stay queued for a later poll.
    """
    selected = []
    claimed_files: set[str] = set()
    for t in tickets:
        files = api._ticket_target_files(t)
        if files and files & claimed_files:
            continue
        selected.append(t)
        claimed_files |= files
    return selected


def _ticket_title(ticket: DevToolsTicket) -> str:
    """Human-readable ticket name for the runner's branch/PR naming (NextJobOut.ticket_titles).

    DevToolsTicket has NO title column — the short imperative title lives on the
    extraction draft (DevToolsExtractedTicket) when the ticket came from chat
    extraction. Prefer that; otherwise fall back to the first non-empty line of
    what_to_do. May return '' (the runner then keeps its legacy branch/PR names).
    """
    # Reverse OneToOne accessor raises an AttributeError subclass when absent,
    # so getattr(..., None) is the safe existence check.
    extracted = getattr(ticket, 'extracted_ticket', None)
    if extracted is not None and extracted.title:
        # Normalize interior whitespace/newlines — LLM-extracted titles can carry
        # '\n', which must never reach `gh pr create --title` or the body bullets.
        # A whitespace-only draft title falls through to the what_to_do fallback.
        title = re.sub(r'\s+', ' ', extracted.title).strip()
        if title:
            return title[:200]
    for line in (ticket.what_to_do or '').splitlines():
        line = re.sub(r'\s+', ' ', line).strip()
        if line:
            return line[:200]
    return ''


def _rulebook_snapshot(project) -> dict:
    """Per-run rulebook provenance captured at claim time. Mirrors the intelligence_level
    snapshot — an edit mid-flight never alters an in-progress run. Null-safe when the
    project has no rulebook yet (state 'none')."""
    rb = ProjectRulebook.objects.filter(project=project).first()
    if rb is None:
        return {
            'rulebook_export_hash': '',
            'rulebook_scan_commit': '',
            'rulebook_state_at_claim': 'none',
        }
    return {
        'rulebook_export_hash': rb.export_hash or '',
        'rulebook_scan_commit': rb.last_scan_commit or '',
        'rulebook_state_at_claim': rb.scan_state,
    }


def _claimed_app_env(project) -> dict:
    """The project's own env vars for the RUN, or {}.

    Fails CLOSED and never raises: the model property already degrades a blob that
    outlived its key to {} with a warning, and a claim that 500s because a secret would
    not decrypt is strictly worse than a run that cannot authenticate — the second at
    least reaches the board with a reason.

    NAMES ARE NOT LOGGED HERE and values never are. The runner logs the names it writes
    (runner/main.py, R148's discipline), which is the one place a human debugging a
    failed run needs them."""
    try:
        cred = ProjectCredential.objects.filter(project=project).first()
        return dict(cred.app_env) if cred is not None else {}
    except Exception:  # noqa: BLE001 — a claim must not die on a credential read
        api.logger.warning(
            'app_env unavailable for project %s — claim ships without it',
            getattr(project, 'id', '?'),
            exc_info=True,
        )
        return {}


def _claimed_plan_block(project, tickets) -> str:
    """The APPROVED plan bytes for a claimed batch, as a self-headed block, or '' (§7).

    THE PROVENANCE GUARD (council precondition #3) is this function, and it fails CLOSED in
    all three ways it can fail:

      * **No plan** — the tickets carry no `plan_id`. '' and nothing is logged: this is the
        ordinary case and always will be.
      * **Two plans in one batch** — v1 `next_job` drains every queued ticket regardless of
        lane, so a batch can span two plans. Ships '' and logs, on the `_claimed_stream_name`
        precedent: handing plan A's bytes to a ticket built from plan B is precisely the
        "executed what nobody blessed" failure, and one wrong plan is worse than no plan.
        (`next_job_v2` claims are lane-scoped, so this is near-unreachable there.)
      * **Revision mismatch** — the ticket's `built_from_revision` is not the plan's
        `built_revision`. Ships '' and logs at ERROR. This is only reachable through DB
        skew, because both values are written in the same atomic Build step; if it ever
        fires, the honest answer is no plan at all. Falling back to the plan's CURRENT bytes
        would be the exact bug the snapshot exists to prevent — the runner would implement
        post-approval edits nobody reviewed, and nothing downstream could tell.

    Why a SNAPSHOT rather than re-reading at claim: §7 keeps the plan editable after Build
    (the tickets captured what they captured), so "the plan" at claim time is not
    necessarily the plan a human approved. `stamp_built` freezes the approved bytes in the
    same atomic update that stamps `built_at`, and this function only ever serves those.
    """
    from .. import plans as plans_mod

    stamped = [t for t in tickets if (t.plan_id or '')]
    if not stamped:
        return ''
    plan_ids = {t.plan_id for t in stamped}
    if len(plan_ids) != 1:
        api.logger.warning(
            '[plans] claim spans %d plans (%s) — shipping NO plan block rather '
            "than one batch member's",
            len(plan_ids),
            sorted(plan_ids),
        )
        return ''
    plan_id = plan_ids.pop()
    plan = plans_mod.read_plan(project, plan_id)
    revisions = {t.built_from_revision for t in stamped}
    if len(revisions) != 1:
        api.logger.error(
            '[plans] claim mixes built_from_revision %s for plan %s — shipping NO plan block',
            sorted(r for r in revisions if r is not None),
            plan_id,
        )
        return ''
    revision = revisions.pop()
    content = plans_mod.approved_bytes(plan, revision)
    if not content.strip():
        api.logger.error(
            '[plans] PROVENANCE MISMATCH: tickets claim plan %s at revision %s, '
            'the plan snapshot is revision %s — shipping NO plan block',
            plan_id,
            revision,
            getattr(plan, 'built_revision', None),
        )
        return ''
    return api.RUNNER_PLAN_BLOCK.format(revision=revision, plan=content.strip())


def _claimed_pr_title(project, tickets, job_ids) -> str:
    """The workspace's `pr_title_template`, RENDERED here at claim (FB-5 Phase 3 D5), or ''.

    '' means "the runner composes its own title", which is byte-for-byte today's behaviour
    and the value every project that never opened the setting will always get. It crosses
    the seam as a finished string precisely so the runner never learns a template language
    it has no variables for — the same reason `knowledge_block` and `plan_block` are
    rendered here rather than fetched there.

    `{id}` is the FIRST JOB's token, matching `pr_naming._job_branch`'s `-j<jobid>` — the
    same run, named the same way on the branch and in the title. Fails CLOSED and never
    raises: a nicer title is worth something, but not a 500 on the claim path.
    """
    if not tickets:
        return ''
    # A key linked after the branch was named still reaches the title here.
    session = issue_keys.batch_session(tickets)
    key = issue_keys.key_of(session)
    # With a key and no template, the default places it (`{ticket}`); with neither, the
    # runner's own title is the default's, keyless.
    template = issue_keys.naming(project).pr_title_template or (
        branch_naming.DEFAULT_PR_TITLE_TEMPLATE if key else ''
    )
    if not template:
        return ''
    try:
        return branch_naming.render_pr_title(
            _ticket_title(tickets[0]),
            f'j{job_ids[0]}' if job_ids else '',
            template,
            issue=key,
            branch=getattr(session, 'base_branch', '') or '',
        )
    except Exception:
        api.logger.warning('[devtools] claim: pr_title render failed for project %s', project.id)
        return ''


def _claimed_audit_body(tickets) -> str:
    """The control-plane-composed PR description for a claimed batch, or ''.

    Today exactly one producer: the Chrome-extension arc. §3.3 of
    CHROME_EXTENSION_ARCHITECTURE ships v1 with NO automated verification on this plane
    (`/preview/verify/` is desktop-only, `verify_supported` is false here by design), so
    `ExtensionBuild.pr_body` is the entire audit surface — and until this field existed it
    reached the build row and the ticket notes but never the pull request it audits.

    Keyed off the STREAM, which is the same join the arc itself uses (OQ-5: one build =
    one stream = one branch = one reused PR). A batch spanning two streams, or none, gets
    '' rather than one build's body attached to another's diff. Fails CLOSED and never
    raises: an audit body is worth a great deal, but not a 500 on the claim path.
    """
    stream_ids = {t.stream_id for t in tickets}
    if len(stream_ids) != 1:
        return ''
    stream_id = stream_ids.pop()
    if stream_id is None:
        return ''
    try:
        from ..models import ExtensionBuild

        build = (
            ExtensionBuild.objects.filter(stream_id=stream_id)
            .exclude(pr_body='')
            .order_by('-id')
            .only('pr_body')
            .first()
        )
        return (build.pr_body if build else '') or ''
    except Exception:  # noqa: BLE001 — a claim must not die on the audit surface
        api.logger.warning('audit body unavailable for stream %s', stream_id, exc_info=True)
        return ''


def _claimed_stream_name(tickets) -> str:
    """The one Stream name shared by a claimed batch, else '' (§2.5 recall tag).

    v2 claims are lane-scoped so this is always unambiguous there; v1 drains every
    queued ticket regardless of lane, and a name that is only true for some of the
    batch is worse than no name — the runner would tag another lane's lessons.
    """
    stream_ids = {t.stream_id for t in tickets}
    if len(stream_ids) != 1:
        return ''
    stream_id = stream_ids.pop()
    if stream_id is None:
        return ''
    session = RunSession.objects.filter(id=stream_id).only('name').first()
    return (session.name if session else '') or ''


# ── Plan mode (CHAT_MODES_V1_PLAN §5/§6a) ────────────────────────────────────
#
# TWINNED VERBATIM with services/llm_core/prompts/chat.py — one wording, two
# planes, on the `_GREP_TOOL_DESCRIPTION` precedent, and pinned by
# devtools.tests.test_chat_modes_twin.PromptTwinTest. A plan that parses on the desktop and renders
# as prose on the web (or asks a differently-worded question) is a product bug either way
# round, and prose asking two files to agree is not a mechanism.
#
# TAIL-APPENDED, never merged into the system prompt. §6a is the council's first
# precondition and THIS is the plane it exists to protect: the system block + the
# conversation are the CACHED FRONT of every request (`cache_control: ephemeral` on the
# system block below), and a per-mode system-prompt swap invalidates that prefix on every
# toggle of the chip. Invisible on the local plane's subscription; PAID, per turn, on this
# one. So the text rides at the very end of the newest user message, and the prefix is
# byte-identical whether or not the chip is armed (test_chat_modes_turn pins exactly that).
#
# It is re-sent on EVERY plan turn. Keep it short enough to be worth that.


# The fold's answered-marker (§4). NOTHING IS PARKED: a questions turn is complete and
# persisted, and the model "resumes" only because the next turn refolds the whole
# transcript. That refold is stateless, so without a marker the model reads its own
# unanswered-looking JSON and asks again. These three blocks are that marker.


# The Build handoff (§7). The transcript still contains the plan the model first wrote,
# so a prepend that does not SAY it supersedes that copy loses to it whenever the user
# has edited the plan — which is the whole point of the pane being an editor.


# The RUNNER handoff (§7, slice 2) — rendered server-side at CLAIM and shipped in the
# payload beside `knowledge_block`, which the runner injects verbatim.
#
# The TEXT now lives in `plans_core` because BOTH control planes render it: this claim and
# the desktop orchestrator's (`orchestrator/app.py`). The same runner binary claims from
# either, so a wording that drifted between them would be a different prompt depending on
# which plane a box happened to talk to — exactly the split `plans_core` exists to prevent
# for the fences. Re-exported under the old name: it is imported by tests and reads as this
# module's constant at every call site.
#
# The bytes are the SNAPSHOT taken at Build (`DevToolsPlan.built_content`), never the
# plan's current content — see plans.approved_bytes.
RUNNER_PLAN_BLOCK = _plans_core.RUNNER_PLAN_BLOCK
