"""The runner→control-plane delivery comms: verified-delivery POST + job heartbeat,
and the scan result that is delivered the same way.

Lifted out of `main.py` (2026-08-29 — the file-size ratchet caps main.py at its
baseline, and the 409 lease-lost handling would have grown it). Reached everywhere as
`main._post_with_retry` / `main._heartbeat_loop` via the seam re-export, so call sites
(main's Phase 1, report.py) and `patch('main.<name>')`-style test patches are
unchanged. The unit tests patch THIS module's `requests`/`time`.
"""

import random
import time

import requests


def _heartbeat_loop(url, headers, stop_event, lease_lost=None, *, job_id=None, interval=300):
    """POST the job heartbeat every 5 minutes while a run cell is active.

    Network errors are silent — wifi drops are normal and the lease absorbs them. A
    409 is different: the server's lease-expiry reaper requeued this batch's jobs
    while we were dark, so NOTHING this runner produces will be recorded. Say so
    loudly, flag `lease_lost` (run_chain checks it between ticket cells and stops
    starting new ones — no mid-agent abort), and stop heartbeating the dead lease.
    """
    while not stop_event.wait(timeout=interval):
        try:
            resp = requests.post(url, headers=headers, timeout=10)
        except Exception:
            continue
        if resp.status_code == 409:
            print(
                f'[varic-runner] HEARTBEAT 409 for job {job_id}: lease lost — the server '
                'requeued this batch and results will NOT be recorded. Finishing the '
                'current cell, starting no new ones.',
                flush=True,
            )
            if lease_lost is not None:
                lease_lost.set()
            return


def _post_with_retry(
    url: str, json: dict, headers: dict, attempts: int = 5, base_timeout: int = 10
) -> bool:
    """POST with verified delivery: 2xx is the only success. Retries non-2xx
    responses and connection/timeout errors with exponential backoff + jitter
    (capped ~30s). Returns True on success, False after exhausting attempts —
    except a 409, which is terminal on the first sight (see below). A 503 that
    names a `Retry-After` is not retried sooner than it asked."""
    for attempt in range(attempts):
        reason = None
        asked = 0.0
        try:
            resp = requests.post(url, json=json, headers=headers, timeout=base_timeout)
            if 200 <= resp.status_code < 300:
                return True
            if resp.status_code == 409:
                # Deterministic conflict: the server says this job's lease was lost
                # (the reaper requeued it while this runner was dark) — retrying
                # cannot succeed and only burns the backoff budget. Abandon
                # gracefully; the caller's False-handling logs and moves on.
                print(f'[varic-runner] POST {url} conflict (409): lease lost — abandoning')
                return False
            reason = f'HTTP {resp.status_code}'
            if resp.status_code == 503:
                asked = _retry_after(resp)
        except requests.exceptions.RequestException as e:
            # Catch the WHOLE requests error tree, not just ConnectionError/Timeout:
            # ChunkedEncodingError, ContentDecodingError, SSLError, etc. must be
            # retried too. If this helper ever raised out of Phase 1 it would leave
            # the job (and later jobs in the batch) stuck 'running' — the exact
            # queue wedge this fix exists to prevent.
            reason = type(e).__name__
        print(f'[varic-runner] POST {url} attempt {attempt + 1}/{attempts} failed: {reason}')
        if attempt < attempts - 1:
            time.sleep(min(30.0, max(asked, (2**attempt) + random.uniform(0, 1))))
    return False


def refuse_jobs(post, base_url: str, headers: dict, job_ids, msg: str) -> None:
    """Fail every job of a claim the runner will not run, with `msg` as the reason, through
    `post` (main's `_post_with_retry`, so a test patching it there sees the call)."""
    print(f'[varic-runner] {msg}', flush=True)
    for jid in job_ids:
        body = {'status': 'failed', 'log_text': msg, 'error_kind': 'infra', 'error_message': msg}
        if not post(
            f'{base_url}/api/devtools/runner/jobs/{jid}/complete/', json=body, headers=headers
        ):
            print(f'[varic-runner] ERROR: could not confirm refusal for job {jid} after retries')


def _retry_after(resp) -> float:
    """The seconds a response's `Retry-After` asks for; 0 when it names none (or a date)."""
    try:
        return max(0.0, float((getattr(resp, 'headers', None) or {}).get('Retry-After', 0)))
    except (TypeError, ValueError):
        return 0.0


def _post_scan_result(
    base_url: str,
    headers: dict,
    scan_id: str,
    *,
    ok: bool,
    head_commit: str = '',
    system_md: str = '',
    cost_usd: float = 0.0,
    error: str = '',
) -> None:
    """POST the terminal scan result with a job completion's delivery discipline.

    The result is a paid model run. Sent once and unchecked, one busy or unreachable
    moment on the backend dropped it: the rulebook sat `scanning` until the 15-minute
    lease ran out and the whole scan was bought again. A repeat of a result the backend
    already took is answered 409 (the scan is no longer in flight), which ends the retry.
    Never raises: a result that cannot be delivered leaves the scan leased, and the
    reclaim task recovers it."""
    delivered = _post_with_retry(
        f'{base_url}/api/devtools/runner/scan-result/',
        json={
            'scan_id': scan_id,
            'ok': ok,
            'head_commit': head_commit,
            'cost_usd': cost_usd,
            'error': error,
            'system_md': system_md,
        },
        headers=headers,
        base_timeout=30,
    )
    if not delivered:
        print(f'[varic-runner] scan-result for {scan_id} was not confirmed', flush=True)
