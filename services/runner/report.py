"""Reporting a finished cell back to the control plane: completion, then logs.

Lifted verbatim out of `main._run_cell`. Two passes over the same job ids, in this
order on purpose: every job is COMPLETED first, then its log is uploaded, so a log
upload that fails can never wedge a job the server already considers finished.

A sibling of main (see `main._seam_module`). Everything from main is reached as
`main.<name>` — `_post_with_retry` and `_redact_secrets` are patched in the suite, and
`ORCHESTRATOR` is a module-level switch the tests flip.

Returns nothing: this is the last thing a cell does, and every failure inside it is
already reported to the server rather than raised at the caller.
"""

import sys
import traceback

main = sys.modules['runner.main']


def report_jobs(
    *,
    job_ids: list,
    ticket_ids: list,
    status: str,
    batch_result,
    delivery_error,
    delivery_notes: list,
    pr_url: str,
    recalled,
    log_text: str,
    python_logs: dict,
    base_url: str,
    headers: dict,
    mark_results: list | None = None,
) -> None:
    """Complete every job, then upload every log. Arguments were all _run_cell locals.

    `mark_results` (EVIDENCE_THROUGH_PLAN §4) is the per-mark outcome list an
    extension-envelope run collected (`mark_results.collect`) — additive on the payload
    exactly like `pr_url`: empty/None is omitted, and a control plane that does not
    know the field ignores it. Sent on every job of the batch (the pr_url precedent);
    the server stamps the build's ledger idempotently."""
    # (it failed the whole batch), else the job's own ticket error, else the most
    # severe (infra first) ticket error in the batch.
    ticket_errors = batch_result.errors if main.ORCHESTRATOR == 'python' else {}
    # Computed domain label per ticket (§2.3). Additive on the payload: a control plane
    # that does not know the field ignores it. The legacy orchestrator path reports no
    # per-ticket file list, so it stamps '' — never a guess.
    ticket_touched = batch_result.files if main.ORCHESTRATOR == 'python' else {}
    for i, jid in enumerate(job_ids):
        tid = ticket_ids[i] if i < len(ticket_ids) else None
        payload = {
            'status': status,
            'domain_tag': main._domain_tag(ticket_touched.get(tid) or [] if tid else []),
        }
        if status == 'failed':
            err = delivery_error or (ticket_errors.get(tid) if tid else None)
            if not err and ticket_errors:
                err = next(
                    (e for e in ticket_errors.values() if e[0] == 'infra'),
                    next(iter(ticket_errors.values())),
                )
            if err:
                payload['error_kind'] = err[0]
                payload['error_message'] = main._redact_secrets(err[1])[:2000]
            if err and len(err) > 2:
                # What GitHub refused, and its words (`push_failure`). Additive; an older
                # control plane ignores both.
                payload['delivery_failure_kind'] = err[2]
                payload['delivery_server_text'] = err[3]
        lesson_ids = recalled.get(tid) if tid else None
        if lesson_ids:
            payload['recalled_lesson_ids'] = lesson_ids
        if pr_url:
            payload['pr_url'] = pr_url
        pr_note = main._delivery_mod._pr_author.note_in(delivery_notes)
        if pr_note:
            payload['pr_note'] = pr_note
        if mark_results:
            payload['mark_results'] = mark_results
        ok = main._post_with_retry(
            f'{base_url}/api/devtools/runner/jobs/{jid}/complete/',
            json=payload,
            headers=headers,
        )
        if not ok:
            print(f'[varic-runner] ERROR: could not confirm completion for job {jid} after retries')

    # Phase 2 — log upload (best-effort, non-blocking). The job is already marked
    # done above, so a missing log never wedges anything. Each job ships its OWN
    # ticket's transcript; legacy path only has the single orchestrator log on job 0.
    delivery_note = '; '.join(delivery_notes)
    for i, jid in enumerate(job_ids):
        tid = ticket_ids[i] if i < len(ticket_ids) else None
        job_log = (
            python_logs.get(tid, '')
            if main.ORCHESTRATOR == 'python'
            else (log_text if i == 0 else '')
        )
        if i == 0 and delivery_note:
            # Push/PR problems after a 'done' completion (silent half-delivery) must be
            # visible server-side, not only in runner stdout.
            job_log = (job_log + '\n\n' if job_log else '') + f'[delivery] {delivery_note}'
        if not job_log:
            continue
        ok = main._post_with_retry(
            f'{base_url}/api/devtools/runner/jobs/{jid}/log/',
            json={'log_text': job_log},
            headers=headers,
            attempts=3,
            base_timeout=30,
        )
        if not ok:
            print(
                f'[varic-runner] Warning: log upload failed for job {jid} (job already completed)'
            )


def print_and_capture_exc() -> str:
    """Print the current traceback to stdout AND return it, so it can reach the job.

    THE AGENT PATH HAD NEVER SENT A LOG. `main.py` set `log_text = ''` with no later
    assignment on that branch, while the legacy branch sets `log_text = res.text` — and the
    ops console renders `View log` from `has_log = bool(log_uri or log_text)`. So
    the ops console said "no log" for EVERY job the agent path ran, not only crashed ones,
    on the path that runs every build.

    The traceback was never missing, only unreachable: `traceback.print_exc()` writes to
    stdout, so the sole copy lived in journalctl on the runner box. On 2026-08-27 that cost
    a real hunt — a one-line AttributeError (`datetime.UTC` on a 3.10 box) surfaced only as
    "runner orchestration crashed: AttributeError(...)" with nothing to read behind it.

    Lives here rather than in main.py because main.py is at its file-size ceiling
    (CODEBASE_RULEBOOK: baselined files may only shrink), and this is the module that
    already owns what a job reports.
    """
    text = traceback.format_exc()
    print(text, file=sys.stderr, flush=True)
    return text
