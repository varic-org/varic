"""The PR body — and on the cloud plane it is the ONLY audit surface (memo §3.3).

There is no automated verification here, so the entire weight of "did it change the
right thing" is on this text and the human reading it. It is written for a reviewer WHO
CANNOT SEE THE DESIGNER'S SCREEN.

WHAT IT RENDERS NOW (2026-08-27, EVIDENCE_THROUGH_PLAN §4): the per-mark LEDGER. The
resolver's verdict vocabulary — bands, evidence classes, skips — is gone from this
surface with the resolver itself. Each mark is one of:

  * **pending**         — queued; the coding run has not reported on it yet;
  * **placed**          — a commit carries it, named by sha (attributed by the
                          `Varic-Mark` trailer, never by commit order);
  * **could not place** — the agent's own stated reason, verbatim;
  * **no outcome**      — the run finished without reporting it. A visible bug,
                          never a swallowed mark.

THE SCREENSHOTS ARE LINKED, NOT EMBEDDED, AND THAT IS NOT A TODO. GitHub renders an
image in a PR body only from a URL its own servers can fetch anonymously; the crops are
served from Varic behind sign-in, so the body NAMES each delivered crop with its
authenticated URL and says who can open it. Stating that beats pretending.

WHERE IT ENDS UP: persisted on `ExtensionBuild.pr_body`, stamped on the stream's first
ticket's notes (`stamp_audit_note`), and shipped to the runner on the claim payload as
`audit_body` (`api_runner_payload._claimed_audit_body`), which the runner SANITIZES and
CAPS on the way out — assume nothing about this text survives verbatim.
"""

from ..models import ExtensionVerdict
from . import marks as extension_marks
from .ingest import entry_ref

#: Ledger decisions that mean "a commit carries this mark" — including the historical
#: resolver-era applied states, so an old build's regenerated body still counts them.
_CHANGED = (
    ExtensionVerdict.Decision.PLACED,
    ExtensionVerdict.Decision.APPLIED,
    ExtensionVerdict.Decision.APPLIED_FLAGGED,
)
_UNPLACED = (
    ExtensionVerdict.Decision.COULD_NOT_PLACE,
    ExtensionVerdict.Decision.NO_OUTCOME,
    ExtensionVerdict.Decision.SKIPPED,  # historical rows only
)


def _mark_section(row, entry, targets) -> list:
    lines = [f'### {extension_marks.describe(entry) if entry else row.entry_id}', '']
    decision = row.decision
    if decision == ExtensionVerdict.Decision.PENDING:
        lines.append(
            '**Queued.** The coding run has not reported on this mark yet — it will end '
            'as a commit or as a stated "could not place".'
        )
    elif decision == ExtensionVerdict.Decision.PLACED:
        sha = f' — commit `{row.commit_sha}`' if row.commit_sha else ''
        lines.append(f'**Placed**{sha}. The commit message carries this mark’s trailer.')
    elif decision == ExtensionVerdict.Decision.COULD_NOT_PLACE:
        reason = row.outcome_reason or 'no reason was given.'
        lines.append(f'**Could not place.** The agent said: {reason}')
    elif decision == ExtensionVerdict.Decision.NO_OUTCOME:
        reason = row.outcome_reason or 'the run finished without reporting this mark'
        lines.append(
            f'**No outcome reported** — {reason}. That is a bug in the run, not a '
            'judgement about the mark; re-run the build to attempt it again.'
        )
    else:
        # A HISTORICAL row (resolver era: applied / applied_flagged / asked / skipped),
        # rendered from what it recorded at the time. New builds never write these.
        note = (row.note or '').strip()
        outcome = str(decision).replace('_', ' ')
        lines.append(f'**{outcome.capitalize()}** (recorded before 2026-08-27).')
        if row.ticket_id:
            lines.append(f'Commit `{row.ticket_id}`.')
        if note:
            lines.append(note)
    if row.route_path:
        lines.append(f'- Marked on `{row.route_path}`')
    blind = extension_marks.blind_spots(entry, targets) if entry else []
    if blind:
        lines += ['', 'What the capture could NOT see:'] + [f'- {b}' for b in blind]
    return lines + ['']


def _screenshots(build) -> list:
    """The crops whose bytes actually ARRIVED. A packet declares assets before they are
    uploaded, so `build.packet['assets']` is a list of intentions; this table is the list
    of facts. An asset that never uploaded is simply not mentioned — a link to bytes that
    do not exist is worse than silence."""
    assets = list(build.assets.all())
    if not assets:
        return []
    lines = [
        '### Screenshots',
        '',
        'Captured from the page. **Not embedded**: these are served from Varic behind '
        'sign-in, and GitHub can only render an image it can fetch anonymously — so an '
        'inline `![]()` here would be a broken image for every reviewer. Open them with '
        'your Varic account.',
        '',
    ]
    for asset in assets:
        size = f'{asset.w}x{asset.h}' if asset.w and asset.h else f'{asset.size} bytes'
        checked = 'digest verified' if asset.verified else 'no digest (page was not https)'
        lines.append(
            f'- `{asset.asset_id}` ({asset.role or "crop"}, {size}, {checked}) — '
            f'/api/devtools/extension/builds/{build.build_id}/assets/{asset.asset_id}/'
        )
    return lines + ['']


def _tally(rows) -> str:
    placed = sum(1 for r in rows if r.decision in _CHANGED)
    pending = sum(1 for r in rows if r.decision == ExtensionVerdict.Decision.PENDING)
    unplaced = sum(1 for r in rows if r.decision in _UNPLACED)
    asked = sum(1 for r in rows if r.decision == ExtensionVerdict.Decision.ASKED)
    bits = [f'{placed} placed']
    if pending:
        bits.append(f'{pending} awaiting the run')
    if unplaced:
        bits.append(f'{unplaced} not placed (each says why below)')
    if asked:
        bits.append(f'{asked} answered by the designer')
    return f'- {len(rows)} mark(s): ' + ', '.join(bits) + '.'


def compose(build) -> str:
    """The whole body, from PERSISTED state only.

    That is the load-bearing property: results arriving hours later regenerate this text
    from the same rows, so the body always describes the branch as it now stands rather
    than as it first opened.
    """
    from resolver_core import parse_packet

    from . import resolve as extension_resolve

    packet = parse_packet(build.packet)
    # KEYED THE WAY THE ROW IS KEYED (`extension_ingest.entry_ref`). A row names its mark
    # by ref, so a map built on the parser's `entry_id` would fail to find the entry for
    # every mark the client left unnamed.
    entries = {entry_ref(e.entry_id, i): e for i, e in enumerate(packet.entries)}
    rows = list(build.verdicts.all())

    # WHAT THE CAPTURE ASKED FOR. Read through `branch_for` rather than off `site.branch`,
    # because the client fills that field with a placeholder it never chose.
    packet_branch = extension_resolve.branch_for(build)
    # EVERY PAGE, not just the one the session began on. The route is what pins which
    # instance of a shared component a change was meant for.
    pages = []
    for route in build.routes or []:
        path = (route or {}).get('path') or ''
        if path and path not in pages:
            pages.append(path)
    if not pages and build.page_path:
        pages = [build.page_path]

    lines = [
        f'Marked up in the browser on **{build.page_url or build.page_path}** and turned '
        'into code by Varic.',
        '',
        f'- Source URL: {build.page_url or "(not captured)"}',
        (
            f'- Route: `{pages[0] if pages else "/"}`'
            if len(pages) < 2
            else '- Routes: ' + ', '.join(f'`{p}`' for p in pages)
        ),
        f'- Measurements are in **{extension_marks.UNITS}**, as captured — not '
        'normalised for zoom or device pixel ratio.',
        _tally(rows),
    ]
    if packet_branch:
        lines.append(f'- The designer chose the branch `{packet_branch}`.')
    lines += [
        '',
        'There is **no automated visual verification** on this plane. This description '
        'is the audit surface: each mark below states its outcome — check the placed '
        'ones against the diff (every placed commit names its mark in a `Varic-Mark` '
        'trailer), and read the stated reason on any that could not be placed.',
        '',
        "What the capture can NEVER see, on every build: rules created with DevTools' **+** "
        'button land in a non-enumerable inspector stylesheet; edits inside stylesheets the '
        'page could not read are invisible; and with no bitmap permission, any change that '
        'only repaints (colour, background, shadow, opacity) without moving or resizing a '
        'box is undetectable. Per-mark blind spots are listed under each mark.',
        '',
    ]
    lines += _screenshots(build)
    for row in rows:
        entry = entries.get(row.entry_id)
        targets = packet.entry_targets(entry) if entry else []
        lines += _mark_section(row, entry, targets)
    return '\n'.join(lines).strip() + '\n'


def body_of(build) -> str:
    """`compose`, plus — when the build did not finish — the fact that it did not.

    FIRST LINE, not last: the runner caps this text on its way onto the pull request
    (`runner/pr_naming.py`), and the one sentence that must survive the cap is the one
    saying the rest of the body is not the whole story.
    """
    body = compose(build)
    reason = (build.failure_reason or '').strip()
    return f'**This build did not finish.** {reason}\n\n{body}' if reason else body


def stamp_audit_note(build) -> None:
    """Put the audit body where a human can actually reach it.

    Belt and braces, on purpose. The claim payload carries this text to the runner
    (`audit_body`, keyed off THIS build's stream) and it lands on the GitHub PR — but a
    build that never gets claimed, or whose results arrive after the PR opened, still
    has to be readable somewhere. The first ticket of the stream — the envelope — is the
    place in the existing UI a reviewer already opens."""
    from ..models import DevToolsTicket

    if not build.stream_id or not build.pr_body:
        return
    first = DevToolsTicket.objects.filter(stream_id=build.stream_id).order_by('id').first()
    if first is None:
        return
    marker = 'PULL REQUEST DESCRIPTION (Varic extension build)'
    notes = first.notes or ''
    head = notes.split(marker)[0].rstrip()
    first.notes = f'{head}\n\n{marker}\n\n{build.pr_body}'.strip()
    first.save(update_fields=['notes', 'updated_at'])


def outcome(build) -> dict:
    """What this build actually DID, as numbers and a pull request — resolved on every
    poll, because the PR arrives later than the build (the runner opens it on its own
    clock after claiming the envelope).

    build -> its ledger rows' tickets -> the RunJob that delivered them. One build is one
    stream, one branch and one reused PR, so the first non-empty url is THE url.
    """
    from ..models import ExtensionVerdict, RunJob

    rows = list(ExtensionVerdict.objects.filter(build=build).values('decision', 'ticket_id'))
    tickets = [r['ticket_id'] for r in rows if r['ticket_id']]
    pr_url = build.pr_url
    if tickets and not pr_url:
        pr_url = (
            RunJob.objects.filter(ticket_id__in=tickets)
            .exclude(pr_url='')
            .order_by('-id')
            .values_list('pr_url', flat=True)
            .first()
            or ''
        )
    changed = {str(d) for d in _CHANGED}
    unplaced = {str(d) for d in _UNPLACED}
    return {
        'changed': sum(1 for r in rows if r['decision'] in changed),
        'asked': sum(1 for r in rows if r['decision'] == str(ExtensionVerdict.Decision.ASKED)),
        'skipped': sum(1 for r in rows if r['decision'] in unplaced),
        'pr_url': pr_url,
    }
