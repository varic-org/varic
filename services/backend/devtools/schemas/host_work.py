"""Schemas for a unit of box work: the claim, the beat and the answer.

`NextWorkOut` carries NO SECRET, deliberately and structurally. The claim holds a
per-deployment advisory lock, so it is the worst place in the system to do a credential
resolution — and the repo already says so in `runner_rulebook`: *"the blob is served
out-of-band, NOT on the claim"*. The box fetches `HostCredentialOut` per unit, `no-store`.
"""

from ninja import Schema


class NextWorkOut(Schema):
    """Everything a box needs to START. Nothing it needs to AUTHENTICATE to a vendor."""

    work_id: int
    kind: str
    #: None for work with no project, only ever sent to a box that said `projectless` (H3).
    project_id: int | None
    project_name: str
    github_repo: str
    default_branch: str
    ref: str = ''
    image: str = ''
    #: How long the claim is believable without a word. The box posts progress well inside
    #: it; the sweeper fails the unit outside it. Sent rather than compiled in, so the
    #: cadence stays the control plane's decision.
    lease_seconds: int
    host_protocol: int
    #: Protocol 2, process units only: which runner lanes to serve (`['tickets']`/`['scan']`),
    #: that the runner ends once its lanes are quiet, and how many runs it may hold at once.
    lanes: list[str] = []
    exit_when_idle: bool = False
    max_concurrency: int = 2
    #: Setup only: what the person typed into the composer, and the commands they said yes to
    #: (the text of a `needs_you` permission ask). The box passes both to the agent.
    note: str = ''
    approve: list[str] = []
    #: Setup: `note` is the person's own words (show it as said), and a paused conversation's
    #: digest for the run that resumes it.
    echo: bool = False
    digest: str = ''
    #: Setup: variables the backend lifted out of `note` into the project env (`redact.lift`);
    #: the box fetches them with the credential, `note` itself only ever holds a mask.
    secrets: list[str] = []
    #: Setup: names it lifted out of `note` and did NOT store, because the project has them.
    kept: list[str] = []
    #: Check: the job's script (`agents_jobs`), reviewed when the agent set it.
    script: str = ''
    #: Setup: Auto / Manual (R439) as the project has it NOW, not when the unit was queued.
    autonomy: str = 'manual'
    #: Setup: 'yes' / 'no' to setting up in the repository's own image, '' until asked.
    repo_image: str = ''
    #: Setup: the saved recipe's `plan.runtimes` (R743), which the next capture prefers while
    #: they still satisfy what the repository declares.
    prior_runtimes: dict[str, str] = {}
    #: "This computer" only ('' and 'api_key' to every other box): the project's folder, and
    #: which Claude credential H6 will hand over. No secret rides the claim.
    repo_path: str = ''
    auth_mode: str = 'api_key'


class WorkProgressIn(Schema):
    """H4 is the ONLY heartbeat. Two endpoints where one does the job is two contract
    surfaces and two ways to disagree about liveness.

    `seq` is monotonic per work id and the server drops `seq <= frame_seq`, so a retry after
    a network blip is idempotent instead of duplicating the transcript.
    """

    seq: int
    phase: str = ''
    #: A process unit: redacted stdout tail. Setup: capture frames.
    frames: list[dict] = []
    #: Whether the process the agent supervises is still running.
    alive: bool = True
    #: Setup: the highest inbox id the box has handed its conversation (at-least-once).
    inbox_ack: int = 0
    #: Setup: a verified result mid-conversation, in `WorkResultIn`'s ok shape. Recorded
    #: (R370) without ending the unit, so the conversation carries on after it.
    checkpoint: dict = {}
    #: Setup: credentials the person gave the conversation, `{NAME: value}`, stored on the
    #: project's app-env (`ProjectCredential.app_env`) and masked in everything kept.
    secrets: dict[str, str] = {}
    #: Setup: what the run is doing right now (`setup_engine.live.snapshot`), kept as the
    #: unit's latest (`HostWork.live_status`), never as a frame (R733).
    status: dict = {}


class WorkProgressOut(Schema):
    """`cancel` costs zero new endpoints and is the channel the Stop button rides: a setup box
    sets the agent's cancel Event off it, a process unit's box stops its runner."""

    cancel: bool = False
    lease_seconds: int
    #: Setup: what the person said since the box's last ack, oldest first.
    inbox: list[dict] = []
    #: Setup: what became of a checkpoint on this post -- `{stored, why}` -- or None.
    recorded: dict | None = None


class WorkResultIn(Schema):
    """The terminal post, once. `ok=False` carries the sentence a PERSON reads — never a
    stack-trace fragment, which nobody outside this repo can act on."""

    ok: bool
    runbook: str = ''
    plan: dict = {}
    verified: bool = False
    partial: bool = False
    #: `blocked_by`, `why_partial`, `weak_check`, `invented`, `where_note`, `credential`.
    detail: dict = {}
    #: Where it ran, for the recorded row: image, runtime, workdir.
    machine: dict = {}
    #: The commit the run checked out: what a recorded setup says it verified.
    commit: str = ''
    error: str = ''
    #: A wall a retry cannot move (an egress allowlist, a missing credential) as opposed to
    #: a failure. The surface paints them differently and must not offer a Try-again into
    #: the identical place.
    blocked: bool = False
    error_kind: str = ''
    #: How a process unit's runner ended. `idle` = it ran out of work and left on its own.
    exit_code: int | None = None
    signal: str = ''
    idle: bool = False
    #: Setup: the run's terminal frame, in the shape the laptop's stream ends on
    #: (`setup_core.frames.done_frame`), so the thread ends a box run the same way.
    frame: dict = {}
    #: Setup: the issue-key rule the repository's own files ask for (`setup_core.naming_rules`).
    naming_rule: dict = {}


class WorkResultOut(Schema):
    stored: bool
    state: str
    reason: str = ''


class HostCredentialOut(Schema):
    """Served `Cache-Control: no-store`, per unit, and derived from the WORK ROW's project —
    there is no `project_id` parameter, so holding a box token is not a licence to read
    every project's secrets one id at a time.

    D3: the credential is the PROJECT's. A project with none never reaches here — the claim
    leaves it queued by name. With the LLM proxy on it arrives as a job token, not the key.
    """

    #: None for work with no project (a check script of an agent with none).
    project_id: int | None
    #: '' while the LLM proxy is on (`VARIC_BOX_LLM_PROXY`): the box gets `llm_token` instead.
    anthropic_key: str = ''
    #: A job token (`vjt_…`) good only at Varic's `/llm/` proxy, for this unit's life.
    llm_token: str = ''
    #: {vendor: base URL} the agent's CLI points at, e.g. ANTHROPIC_BASE_URL.
    llm_base_urls: dict = {}
    github_token: str = ''
    github_repo: str = ''
    default_branch: str = ''
    #: The project's own app env, so a project whose DATABASE_URL lives in its credentials
    #: can actually boot inside the container.
    app_env: dict = {}
    #: "This computer" only, where no proxy stands between two processes on one machine:
    #: the folder, which credential the project spends on Claude, and -- for 'subscription'
    #: -- its token (then `anthropic_key` is ''). A server box is never sent any of the three.
    repo_path: str = ''
    auth_mode: str = 'api_key'
    oauth_token: str = ''
    #: The model a setup run of this project runs on, exactly: the one picked for setup, else
    #: the writer's provider's middle tier (`setup_models`). '' on an older backend: the agent
    #: then picks as it used to.
    setup_model: str = ''
    #: "This computer" only: `{provider: key}` for that provider when it is not Claude.
    provider_keys: dict = {}
    #: "This computer" only: the ChatGPT sign-in (codex's `auth.json`) an OpenAI writer spends
    #: in place of `provider_keys`, for a project signed in with ChatGPT.
    codex_auth: str = ''
    #: A writer on the project's own server: what the connect found (`wire`, `accepts`,
    #: `tool_support`, `window`), plus `base_url`/`token` where no relay stands between --
    #: under the LLM proxy a box dials `llm_base_urls['endpoint']` on `llm_token` instead.
    endpoint: dict = {}
    #: The setup model's window from its gateway's listing (OpenRouter's `context_length`),
    #: None where nobody said: the box's own loop trims to it before the gateway refuses.
    setup_window: int | None = None


class HostRunnerTokenOut(Schema):
    """H7: the project's runner token, for ONE held ticket or scan unit, `no-store`. It is the
    token the runner already speaks `/runner/*` with -- the box token never reaches the runner,
    and the runner token never opens `/host/*`."""

    project_id: int
    runner_token: str
    #: Who the runner's commits are by (`credresolve.commit_author`); empty when unknown.
    git_name: str = ''
    git_email: str = ''
