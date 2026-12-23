"""Runner-facing run/job lifecycle. NextJobOut deliberately stays in api.py (see its comment there).

Moved verbatim out of devtools/api/__init__.py; re-exported from devtools.schemas.
"""

from ninja import Schema


class RunnerTicketPatch(Schema):
    runner_branch: str | None = None
    current_status: str | None = None
    new_status: str | None = None
    last_cost_usd: float | None = None
    last_turns: int | None = None
    last_run_note: str | None = None
    # Why the finished ticket was not reviewed; '' = it was. None (an older runner) = unsaid.
    review_note: str | None = None


class MarkResult(Schema):
    """One mark's outcome as a runner reports it. Accepted and not acted on."""

    key: str
    outcome: str
    sha: str = ''
    reason: str = ''


class StopRequestsOut(Schema):
    """Which of the job ids a runner asked about it should stop working on."""

    stop: list[int] = []


class CompleteJobRequest(Schema):
    status: str  # 'done' or 'failed'
    log_text: str = ''
    # Accepted from the runner and not acted on.
    mark_results: list[MarkResult] = []
    pr_url: str = ''  # structural PR link (additive; back-compat — old runners omit it)
    pr_note: str = ''  # why the connected account opened it and not Varic (additive)
    # Structured failure reason (additive; back-compat — old runners omit them).
    # error_kind ∈ 'infra' | 'agent' | 'delivery' | 'timeout' | ''.
    error_kind: str = ''
    error_message: str = ''
    # error_kind == 'delivery' (additive): why GitHub refused, and GitHub's own words.
    delivery_failure_kind: str = ''
    delivery_server_text: str = ''
    # §2.3: the runner buckets the run's touched paths by top-level monorepo dir and
    # reports the result here. Computed, non-authoritative, stamped onto the ticket.
    # Additive/defaulted — old runners omit it and the ticket keeps its previous tag.
    domain_tag: str = ''


class PullRequestTokenIn(Schema):
    """What is about to be delivered: a running job."""

    job_id: int | None = None


class PullRequestTokenOut(Schema):
    token: str = ''  # '' = open it from the connected account
    note: str = ''  # why, when the project chose Varic


class JobLogRequest(Schema):
    log_text: str
