# Runner ↔ Control-Plane Contract — **two version counters**

**Status:** LIVE. Source of truth for the HTTP surface between the runner (`runner/main.py`) and its control plane, the Django backend (`services/backend`). The *surface* is frozen; the *numbers* are two independent counters (see [Versioning policy](#versioning-policy)) — the runner↔backend counter in `backend/devtools/api/__init__.py` is at **3**, the desktop shell pair (`apps/desktop/main.js`, `infra/scripts/release-ui.mjs`) at **20**.
**Companion:** LOCAL_MODE_PLAN.md (the epic), §2 (the keystone rationale); FULL_SUBSCRIPTION_LOCAL_PLAN.md (M7, the subscription-auth slice); LOCAL_CLOUD_PARITY_PLAN.md §7.3 (the two-counter decision).

**v3 (Streams), runner↔backend counter:** the runner-facing **merge-op lifecycle** — `GET /runner/next-merge-op/` (claim a Sync/Ship, `MergeOpOut`) + `POST /runner/merge-op-result/` (report the outcome, `MergeOpResult`) — plus the per-Stream `base_branch` already carried on the claim (`NextJobOut.base_branch`, optional, default `null`). Additive: a v1/v2 runner that never polls the merge-op endpoints is unaffected. Served by `devtools/api/runner_merge.py`.

**Additive, NO bump (2026-08-27, extension evidence-through — the `pr_url`/`error_kind` precedent):** `CompleteJobRequest` (C2) gained **`mark_results`** (`[{key, outcome: "placed"|"could_not_place", sha?, reason?}]`, default `[]`) — an extension-envelope run's per-mark outcomes, stamped onto the build's ledger by `complete_job`; omitted by old runners, and never required. Two **additive runner-token endpoints** joined the surface for the extension screenshot rail: `GET /api/devtools/runner/extension-assets/?ticket_id=EXT-…` → `{assets: [{key, asset_id, media_type, size, url}]}` and `GET /api/devtools/runner/extension-assets/{asset_id}/` → the crop's bytes (project-scoped by the token; ≤ 2 MiB per asset). A runner that never polls them is unaffected (an image-blind harness deliberately does not), so neither counter moves.

**v2 (M7 Phase 5a):** `RunnerCredentialsOut` (C4) gained two **additive, defaulted** fields — `auth_mode` (default `"api_key"`) and `oauth_token` (default `null`). `auth_mode` was at v2 **derived from `execution_mode`** (`local ⟹ subscription`, `cloud ⟹ api_key`); in the Django backend it is now the project's stored `model_access` (see C4 below — the wire shape is unchanged, so no version bump). A missing/absent `auth_mode` ⟹ `"api_key"`, so a v1 control plane and the api-key path stay byte-behavior-unchanged (the runner's `apply_claude_auth` defaults to the api-key path). The bump records that a subscription-auth shape now exists; nothing in v2 is a breaking removal/rename.

---

## Why this document exists

The runner talks to a control plane over HTTP. There is one implementation of that control plane — the Django backend (`backend/devtools/api/`) — running on two profiles: hosted (Postgres) and desktop (one SQLite file, on `127.0.0.1` inside the desktop app). The runner and the box agent deploy on their own schedule, so the surface is a promise to code already in the field and must be **frozen and versioned**. This file is that freeze.

> **The non-negotiable invariant:** the runner NEVER branches on cloud-vs-local internally. It knows only a **base URL** and the **`execution_mode`** field that arrives on the claim. There is no `if local:` sprawl in `runner/main.py`. Every behavioral difference (push vs no-push, fetch-origin vs local-ref, creds-less = fail vs success) is driven by the claim field + a small set of env toggles — never by the runner knowing which backend profile answered. The contract is the firewall that keeps the runner a single code path.

---

## The frozen surface (v1)

Every call is to `{base_url}` with `Authorization: Bearer <token>`. **The project is always derived server-side from the token** — the runner never sends a project id.

Endpoints are referenced by **symbol**, not line number — line numbers drift; symbols don't.

| # | Method + path | Runner caller | Kind | Request | Response |
|---|---|---|---|---|---|
| C1 | `GET /api/devtools/runner/next-job-v2/` | poll loop | **dynamic** (queue/claim) | — | `204` idle · `200 NextJobOut` · `401` bad token |
| C2 | `POST /api/devtools/runner/jobs/{id}/complete/` | completion | **dynamic** (status) | `{status, log_text}` (`CompleteJobRequest`) | `200` |
| C3 | `POST /api/devtools/runner/jobs/{id}/heartbeat/` | `_heartbeat_loop` | **dynamic** (liveness) | — | `200` |
| C4 | `GET /api/devtools/runner/credentials/` | `_fetch_credentials` | **dynamic** (secrets) | — | `200 RunnerCredentialsOut` · `404` none |
| C5 | *retired* — `/api/devtools/runner/agent-context/` | — | — | — | No runner calls it and the backend never served it; the number is kept so C6–C12 do not shift. |
| C6 | `GET /api/devtools/runner/rulebook/` | `_fetch_rulebook` | **static-ish** (rulebook export) | — | `200 RunnerRulebookOut` |
| C7 | `GET /api/devtools/runner/tickets/` | `_fetch_tickets` | **dynamic** (ticket bodies) | — | `200 {ticket_id: {…}}` |
| C8 | `PATCH /api/devtools/runner/tickets/{id}/` | branch/status stamp | **dynamic** | `{runner_branch?, status?, …}` | `200` |
| C9 | `GET /api/devtools/runner/next-scan/` | `_poll_and_dispatch_scan` | **dynamic** (rulebook scan claim) | — | `200 NextScanOut` (empty = idle) |
| C10 | `POST /api/devtools/runner/scan-heartbeat/` | `_scan_heartbeat_loop` | **dynamic** | `{scan_id}` | `200` |
| C11 | `POST /api/devtools/runner/scan-result/` | `_post_scan_result` | **dynamic** | `{scan_id, ok, …}` | `200` |
| C12 | `POST /api/devtools/runner/jobs/{id}/log/` | log upload | **dynamic** | log body | `200` |

| C13 | `GET /api/devtools/runner/jobs/stop-requests/?jobs=<id,id,…>` | `runner/stop.py::_watch` (every `VARIC_STOP_POLL_S`, default 3 s, while a cell runs) | **dynamic**, read-only | — | `200 {stop: [job ids]}` · `400` a malformed list · `401` bad token |

**C13 is additive, NO bump (2026-10-07).** A runner that predates it never calls it; a runner that has it and gets `404`/`405` from an older backend stops asking for that cell. `stop` lists the asked ids the runner must stop working on: a job somebody asked to stop (`RunJob.cancel_requested`, still `running`), and a job that no longer exists for the token's project (its ticket was deleted, the row cascaded). The runner ends that ticket's CLI process tree, PATCHes the ticket `blocked` with the reason (C8) and completes the job `failed` with `error_kind: "stopped"` (C2). The capability is `?caps=stop` on the claim (C1, and accepted on the legacy `next-job/`): the backend records it per job (`RunJob.can_stop`), and a Stop for a job claimed WITHOUT it is settled server-side at once, because nothing would ever report it. `TicketRow` gained `stop_requested` (defaulted `false`): the stop was asked for and the runner has not reported yet.

**Kind:** *dynamic* endpoints read or write per-run state (queue, status, leases); the *static-ish* one (C6) serves a rendered export that changes only when the rulebook does.

### Streams merge-op loop (runner-facing, out-of-band like the scan loop)

Two additional runner-facing endpoints drive the per-Stream merge queue (Sync/Ship). Like the rulebook-scan poll (C9–C11) they are a separate slow poll, not part of the per-job C1–C12 cycle.

| Method + path | Runner caller | Kind | Request | Response |
|---|---|---|---|---|
| `GET /api/devtools/runner/next-merge-op/` | merge-op poll | **dynamic** (claim sync/ship, leased) | — | `204` idle · `200 MergeOpOut` |
| `POST /api/devtools/runner/merge-op-result/` | merge-op completion | **dynamic** (outcome) | `MergeOpResult` | `200` · `404` unknown stream |

**Additive, NO bump (2026-09-05, the `mark_results` precedent):** `MergeOpOut` gained **`harness`** (the resolved harness dict, same shape as `NextJobOut.harness`, default `null`) — so the merge cell resolves its conflict model per project (`mergecell.py` already reads `data.get('harness')` and falls back to the DEFAULT_TIER baseline when absent). Sent by `api/runner_merge.py` via `_harness_config(project, override=stream.harness)`. An old runner that ignores it keeps the previous behaviour byte-for-byte.

**Additive, NO bump (2026-10-06):** a third op, **`deliver`** — push the stream's branch and open its pull request again after a run's own delivery was refused; no model runs. `MergeOpOut` gained `delivery_mode`, `ticket_ids[]`, `ticket_titles[]`, `pr_title` (all defaulted, set for `deliver` only); `MergeOpResult` gained `pr_url` and the outcome `"delivered"`. Only handed to a runner advertising `?caps=deliver`, so a runner that predates it never sees one. A `shipped` result's `note` is now kept for every stream (it was kept for user-owned branches only): a local ship uses it to say the target branch is ahead of origin and was not pushed (`StreamOut.ship_note`). Customer API, additive/defaulted: `TicketRow.delivery_state` / `delivery_note` / `cost_basis`, `StreamOut.ship_note` / `undelivered_count`, `GET /tickets/?light=true` (empty `raw_markdown`), `POST /tickets/{id}/retry-delivery/`.

**Additive, NO bump (2026-12-11): Push under a different name.** GitHub refused the stream's branch NAME (a pre-receive hook, a ruleset), so `deliver` can push the same commits under another one. `MergeOpOut` gained **`deliver_as`** (default `''` = the branch's own name): the runner refuses it before pushing when a local branch already has that name or GitHub holds it for other commits (`failure_kind: name_taken`), else pushes `<base_branch>:refs/heads/<deliver_as>`, finds/opens the pull request from `deliver_as` (`gh pr view` / `gh pr create --head`), and once the push lands renames its local branch (`git branch -m`, never forced). Only handed to a runner advertising **`?caps=deliver-as`**; a runner without it gets nothing and the op waits for one that has it, the stream's `merge_note` saying the copy of Varic is too old — never a rename silently pushed under the refused name. `MergeOpResult` gained **`deliver_as`** (the claim's `deliver_as` echoed back, `''` for a plain retry; absent from a runner that predates it, which is settled as before): a result whose echo is not the stream's pending `deliver_as` settles nothing — except a `delivered` whose `delivered_as` is the stream's current branch, which still delivers the jobs — and is logged and dropped; a matching one is applied under a row lock so `deliver_as`, `merge_state` and `base_branch` change together. It also gained **`failure_kind`**, **`server_text`** (outcome `failed`) and **`delivered_as`** (the name the work was pushed under: outcome `delivered`, or `failed` with `failure_kind: pull_request` when the push landed but no pull request opened). `CompleteJobRequest` (C2) gained **`delivery_failure_kind`** and **`delivery_server_text`** (with `error_kind: "delivery"`). `failure_kind` ∈ `branch_refused | push_refused | name_taken | auth | network | pull_request | other` (the runner's `push_failure.KINDS` and the backend's `delivery.KINDS`, pinned equal by `runner/tests/test_push_failure.py`) (`runner/push_failure.py`, which also trims GitHub's `remote:` lines into `server_text`); the backend stores any other value as `other` and cuts `server_text` to 2,000 chars. When `delivered_as` equals the queued name the backend moves `RunSession.base_branch` (and each ticket's `runner_branch`) to it — the stream stays varic-owned — and saves `deliver_as_template` to `Project.branch_template` (one no longer valid is left unsaved and the stream's `merge_note` says so). No ticket of a stream is claimed while it is `delivering`, and the rename is not queued over a ticket queued or running. A late `delivered` result whose `delivered_as` is the stream's current branch is settled even after the stream left `delivering`. Customer API, additive/defaulted: `TicketRow.delivery_failure_kind` / `delivery_server_text` / `delivery_tried_name` / `delivery_pending_name`, `POST /tickets/{id}/deliver-as/check/` (`DeliverAsCheckOut` incl. `can_save_pattern`, writes nothing), `POST /tickets/{id}/deliver-as/` (`TicketRow`; `409` busy / open pull request / user-owned branch / a ticket queued or running, `403` a pattern from someone who is not the project's owner or a workspace admin, `422 {detail, field: branch|branch_template}`).

- `MergeOpOut`: `{ op ("sync"|"ship"), stream_id, base_branch (the stream's stored work branch — the runner uses it verbatim and never re-derives it from `stream_id`), default_branch, conflict_choice }`.
- `MergeOpResult`: `{ stream_id, op, outcome ("synced"|"conflict"|"shipped"|"failed"), behind_count, last_main_sha, conflict_detail, conflict_options[], note }`.
- **Serialized ship:** at most one `ship` is leased project-wide at a time (the merge queue — first to ship wins); `sync`s for different streams run concurrently. Lease is 15 min and reclaimable on expiry. (`api/runner_merge.py:next_merge_op`.)

---

## Frozen payload shapes

### `NextJobOut` (C1) — where `execution_mode` and `contract_version` ride
```
{ job_id, ticket_id, job_ids[], ticket_ids[], run_id,
  base_branch?,
  intelligence_level,                 # per-project tier (precedent)
  execution_mode,                     # "cloud" | "local"   ← M2
  contract_version }                  # int, = CONTRACT_VERSION ← M2
```
- `execution_mode` is a **snapshot** taken from the project onto the `Run` at claim time (mirrors `intelligence_level`), so a mid-flight settings toggle never changes an in-flight run. Default `"cloud"` → old runners and existing projects are unaffected.
- The runner feeds it into a **single predicate**: `is_local_delivery = bool(VARIC_LOCAL_REPO) or execution_mode == 'local'`. That predicate — not which backend profile answered — drives every local/cloud fork.

> **Local-project routing invariant (a provisioning convention, not enforced in code).** A project with `execution_mode='local'` must only ever be served by a **local-capable runner** (one with `VARIC_LOCAL_REPO` set). It holds by token-per-project provisioning: on the desktop profile the app starts one runner per local project itself, with that project's token and `VARIC_LOCAL_REPO=<repo_path>` (`GET /api/devtools/host/local-projects/`). The footgun: if a *cloud* runner (no `VARIC_LOCAL_REPO`, `PER_PROJECT_REPO=1`) were ever handed a local project's token, `execution_mode='local'` would make it skip push and leave the branch in a throwaway clone — silent loss. The repo-setup path keys only off the env flag, not the claim, so the cloud runner never "becomes" local; it just stops pushing.

### `RunnerCredentialsOut` (C4) — where `auth_mode` and `oauth_token` ride (v2)
```
{ github_token, anthropic_key, github_repo, default_branch,
  auth_mode,                          # "api_key" (default) | "subscription"  ← v2
  oauth_token,                        # subscription Claude OAuth token | null ← v2
  endpoint,                           # {base_url, token, wire, windows} | {}  (additive, 2026-10-19)
  codex_auth }                        # ChatGPT sign-in (codex auth.json) | ''  (additive, 2026-10-19)
```

> **`codex_auth` (additive, defaulted `''`, no version bump)** is a ChatGPT sign-in for a project
> on this computer (`agents_chatgpt.spends`): its OpenAI models spend it on the codex CLI, and the
> OpenAI key is then left out of `provider_keys`. A box is never sent it (R435).

> **An OpenRouter model (`openrouter/<vendor>/<model>`, 2026-12-05, no new field, no version
> bump)** rides the two maps the response already carries: `provider_keys.openrouter` is the
> project's own key for a runner on its own, and under a box a job token with
> `llm_base_urls.openrouter` = `<PUBLIC_APP_URL>/llm/openrouter/v1`. The runner runs the id on pi
> (`runner/runtime/pi.py` `HOSTED_SERVERS`), on chat completions, and asks for it with ONE
> `openrouter/` taken off (`anthropic/claude-sonnet-4.5`). A project holding no OpenRouter key is
> sent neither a key nor a token for it, and the stage is refused by name before anything spawns.

> **`endpoint` (additive, defaulted `{}`, no version bump)** is the project's own server for a
> model on it (`endpoint/<name>`, run on pi): `base_url` is the base pi dials on `wire`
> (`urlguard.agent_url`), `token` its key, `windows` `{model: tokens}` the connect measured.
> Under a box (R435) it is Varic's relay (`/llm/endpoint`) and a job token instead.
> **`auth_mode` is the project's stored `model_access`, read in ONE place (C4).** Rows that predate the field keep the old derivation's value (`local ⟹ subscription`, `cloud ⟹ api_key`), and a create that names no choice still gets it. For **subscription**, `oauth_token` carries the user's Claude subscription token and `anthropic_key` is irrelevant; for **api_key**, `anthropic_key` is the credential and `oauth_token` is `null`. The runner injects the right one via the single `apply_claude_auth(env, creds)` helper: subscription → `CLAUDE_CODE_OAUTH_TOKEN` (and `ANTHROPIC_API_KEY` is **popped** — the api key wins if both are present, so it must be absent); api_key → `ANTHROPIC_API_KEY` exactly as before.
>
> **Backward-compat / cloud byte-behavior-unchanged.** The two fields are additive + defaulted. A v1 control plane sends neither → the runner reads `auth_mode` absent ⟹ `"api_key"` and behaves exactly as v1. A project on `model_access='api_key'` (every cloud project that has not chosen otherwise) gets `auth_mode='api_key'`, `oauth_token=None`, `anthropic_key` as today — the api-key injection path is untouched. `oauth_token` is non-null only for `model_access='subscription'` with a token stored, which needs the backend setting `MODEL_ACCESS_SUBSCRIPTION_STORE` (off on hosted, on in the desktop profile): with it off no token is accepted or served, and hosted answers exactly as it did at v2. A project a box runs (the LLM proxy, R435) is always served `auth_mode='api_key'` and no token, whatever it chose or stored before.
>
> **Per-project, else per-workspace, resolution (D3).** Where `MODEL_ACCESS_SUBSCRIPTION_STORE` is on, the subscription token is stored through `devtools/credresolve` (encrypted `Connection.secret_config`) on the project — `PUT /projects/{id}/credentials/` as `claude_oauth_token` — or on its workspace — `PUT /workspaces/{id}/ai-keys/` with `provider: 'subscription'` — and never returned by a read. The project's own token wins; `anthropic_key` and the provider keys resolve the same way.

In **local** delivery: `anthropic_key` is the **only** field that must be real (the user's own key). `github_token`/`github_repo` are **OPTIONAL** (M5):
- **empty** (default) → branch only: the runner leaves a local branch and does not push. This is M1 behavior, unchanged.
- **present** (the user opted in) → **local + PR**: the runner ALSO pushes the branch and opens a PR, on top of the local branch. This is the second delivery axis from LOCAL_MODE_PLAN.md §7 ("delivery driven by execution_mode + presence of github creds"). The pushed branch is based on the user's **local refs** (their local state) — intended semantics for this advanced opt-in. **Caveat:** the PR base is the user's locally checked-out branch name; if that branch doesn't exist on the remote, `gh pr create` warns and is skipped — the push already landed and the run stays `done`, so no work is lost. The local branch is always the source of truth in local mode.

The runner's delivery fork keys off **github-creds-presence** (`has_github_creds = bool(github_token and github_repo)`), NOT the local/cloud flag: cloud-with-creds and local-with-creds both push+PR; cloud-without-creds hard-fails (never silently lose work on the shared box); local-without-creds is branch-only success.

### Others
- `RunnerRulebookOut` (C6): `{ export, export_hash, scan_state, last_scan_commit, responsive_profile }`.
**C8 gained `review_note`, additive, NO bump (2026-10-07).** `RunnerTicketPatch.review_note` (`str | null`): why no reviewer reached a verdict on the run that finished the ticket, sent on the PATCH that moves it to `done`; `''` = it was reviewed, absent/`null` (an older runner) = unsaid and nothing is changed. Cut to 600 characters, like `last_run_note` (was 300; migration `0144`, an older backend still cuts at 300). The ticket is `done` either way: a review is advisory. Customer API, additive/defaulted: `TicketRow.review_note` (served for a `done` ticket only; cleared by Reset), `StreamOut.unreviewed_count` (those tickets are in `done_count` too).

- `error_kind` (C2) is an open vocabulary: `infra | agent | delivery | timeout | box_lost | oom | stopped`, and `cancelled` on a Run the backend settled itself. `oom` = the box's runner was killed for memory (H5), or the runner's agent CLI exited 137/-9 with nothing in the runner stopping it (the job is interrupted, commits kept on the branch); its ticket blocks at once. `stopped` = a person stopped the ticket; `timeout` now also covers a model CLI that printed nothing for `VARIC_NO_PROGRESS_S`.
- `CompleteJobRequest` (C2): `{ status, log_text }` plus the additive, defaulted tail (`recalled_lesson_ids`, `pr_url`, `error_kind`, `error_message`, `domain_tag`, `mark_results`, `delivery_failure_kind`, `delivery_server_text`) — every one safe to omit AND safe to ignore.

---

## The worker-box surface (a SECOND client class)

**Status:** LIVE from PR 2 of the worker-box epic. A **worker box** is one machine that runs work for a whole deployment — many repositories, one identity, one install. It is NOT a runner process: a runner is one-project-by-construction (`services/runner/main.py` does a process-global `os.chdir` at startup and `RunnerToken` carries `UniqueConstraint(fields=['project'])`), so the box needed an object of its own. That object is `WorkerHost`.

**Two disjoint secret spaces, and they must stay disjoint.** A `RunnerToken` is one project's secret; a `WorkerHost.token` is a box. Neither authenticates against the other, and `devtools.tests.test_worker_host` asserts it rather than asserting it in prose. The namespace is `/host/`, not `/runner/`, for the same reason: mixing them invites the next person to hand a box a `RunnerToken` "since it's already there".

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| H1 | `POST /api/devtools/host/observed/` | startup, then every 60s | `WorkerHostAuth` | `HostObservedIn` → `HostObservedOut` |
| H2 | `GET /api/devtools/host/assignments/` | every 60s | `WorkerHostAuth` | → `HostAssignmentsOut`, `Cache-Control: no-store` |
| — | `GET /api/devtools/workspaces/{id}/boxes/uninstall-command/` | by the app, once a box has been removed | session, any workspace member | → `{ uninstall_command }` (`curl -fsSL <PUBLIC_APP_URL>/box/uninstall.sh \| sudo sh`) · `403` not a member |
| H0 | `POST /api/devtools/host/enroll/` | once, by `install.sh` | none (the install token is the credential) | `BoxEnrollIn {install_token, hostname, os}` → `BoxEnrollOut {token, box_name, host_protocol}` · `409 {detail}` used / expired / unknown |

- **The box token is stored only as sha256** (migration `0128`). `WorkerHostAuth` looks it up by hash. A person never holds it: any workspace member copies a single-use install command (`vbx_…`, 24 h) whose token H0 spends for the box's long-lived `vbh_…`, returned exactly once. A re-enroll rotates it; the replaced token is accepted only on H4/H5 for a unit claimed before the rotation.

- `HostObservedIn`: `{ agent_version, container_runtime, runtime_version, isolation, disk_free_gb, workspace_root, last_error, runner_version, host_protocol }` (the last two from protocol 2, defaulted: `runner_version` is stored on `WorkerHost.runner_version`, `host_protocol` is the highest the agent speaks) — **host-owned columns and nothing else**. The schema cannot express `name`, `enabled`, `work_kinds` or `max_concurrent`, which is a stronger guarantee than a handler remembering not to read them. This is `RunnerInstance`'s desired-vs-observed ownership contract, copied.
- `HostObservedOut`: `{ name, enabled, work_kinds, max_concurrent, poll_interval_s, observed_interval_s, host_protocol }` — what the control plane decided, so a box that is disabled or granted no work kinds can say so in its own journal instead of polling into silence.
- `HostAssignmentsOut`: `{ host, enabled, work_kinds, projects: [{ project_id, name, github_repo, default_branch, work_kinds }] }`. **No secret rides this response.** A ticket or scan unit's per-project `RunnerToken` is fetched out of band, per held unit, from H7; minting one here for every project in the deployment would put a write and a new secret on a 60s poll for boxes that do no ticket work at all.
- **A box is one workspace's machine.** It serves the projects assigned to it (`Project.box`) and nothing else, minus an explicit `WorkerHostProject` row with `allowed=False`. The claim, `live_host_exists` and "is this unit yours" are all scoped by `project.box = host` (or, for a unit pinned to one box, `pinned_to = host`) and `workspace = host.workspace`; a box with no workspace claims nothing. (Migration `0127` replaced the earlier allow-every-project default, which on a multi-tenant deployment let one customer's box clone another's repo.)
- **`HOST_PROTOCOL_VERSION = 2`** (`devtools/api/host.py`) and **NEITHER `CONTRACT_VERSION` moves.** No runner-facing endpoint changes and no desktop shape changes. 2 added process units (below); every new field is additive with a default, so a v1 agent keeps working and is simply never handed one. It is deliberately not spelled `CONTRACT_VERSION`: this repo already has two counters with that name, and the way a third becomes a fourth kind of confusion is by sharing the name.
- **The legacy converger is gone (2026-09-27, PR9).** `/runner/desired-state/`, `/runner/observed/` and `HOST_PROVISION_TOKEN` were deleted with the fleet. `GET /projects/{id}/runner/` and its four POST siblings keep their `RunnerInstanceOut` shape for installed desktops; the POSTs are no-ops.
- **`/api/devtools/workers/`** (the operator's fleet list and token mint, session auth, staff only; `devtools/api/host.py`) is served by the backend on both profiles.

### Claiming work (H3–H7; H3–H6 LIVE from PR 3, H7 and process units from protocol 2)

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| H3 | `GET /api/devtools/host/next-work/?kinds=setup,tickets,rulebook_scan&protocol=2&caps=projectless` | every 5s | `WorkerHostAuth` | → `204` idle · `200 NextWorkOut` (`project_id` null only for a box that sent `caps=projectless`) |
| H4 | `POST /api/devtools/host/work/{work_id}/progress/` | ≤10s while running | `WorkerHostAuth` | `WorkProgressIn` → `WorkProgressOut` · `409` stale |
| H5 | `POST /api/devtools/host/work/{work_id}/result/` | terminal, once | `WorkerHostAuth` | `WorkResultIn` (additive `commit`: the checkout a setup ran on) → `WorkResultOut` · `409` stale |
| H6 | `GET /api/devtools/host/work/{work_id}/credential/` | once per unit | `WorkerHostAuth` | → `HostCredentialOut`, `Cache-Control: no-store` · `409` not yours |
| H7 | `GET /api/devtools/host/work/{work_id}/runner-token/` | once per ticket/scan unit | `WorkerHostAuth` | → `HostRunnerTokenOut {project_id, runner_token, git_name, git_email}` (additive: who the runner commits as; empty when unknown), `Cache-Control: no-store` · `409` not yours, or a kind that runs no runner (setup) |
| H8 | `GET /api/devtools/host/work/{work_id}/agent/` | once per `agents` unit | `WorkerHostAuth` | → the turn spec `{turn_id, agent_id, project_id, session, prompt, fresh, background, history, agent, login, github_repo, default_branch, github_token, folder, varic_tools, memory, files}` (`login` may carry `base_url`, additive), `Cache-Control: no-store` · `409` not yours, not an agent turn, or no login |

- `NextWorkOut`: `{ work_id, kind, project_id, project_name, github_repo, default_branch, ref, image, lease_seconds, host_protocol, lanes, exit_when_idle, max_concurrency }` — `default_branch` is the repository's own default as GitHub or the folder states it, or a branch a person chose; `''` when nobody could learn it, and the box then checks out the repository's own `HEAD`, never a guessed `main`. The last three are for a process unit: the runner lanes to serve (`['tickets']` / `['scan']`, `[]` for setup), that it exits once its lanes are quiet, and how many runs it may hold (2). **NO SECRET RIDES THE CLAIM** — it holds a per-deployment advisory lock, and this repo's own rule is that a credential blob is served out of band. `204` is the ordinary answer on a 5-second poll, not an error.
- **Work with no project (`caps=projectless`).** An agent with no project (`Agent.project` NULL) queues its turns, background commands and job checks with `HostWork.project` NULL, `workspace` set, and PINNED to the box it runs on: its "Runs on" box (`Agent.box`), else the workspace's default box, else — on the desktop profile — "This computer" (`devtools/execution.py`, the one place box, folder and credential scope are decided). The server hands such a unit only to a box whose agent sent `caps=projectless` on H3: an older agent reads the project of everything it claims, and a unit it would mishandle is worse than one it never sees. `NextWorkOut.project_id` and `HostCredentialOut.project_id` are then `null` (`project_name`, `github_repo` and `default_branch` `''`), and H6 hands nothing for it: its login rides H8. Agent slots count per box across project and project-less units. A capability, not a protocol bump: `HOST_PROTOCOL_VERSION` does not move.
- **Agents and skills belong to the workspace (R565, R566, R567; `devtools.0164`, `agentbuilder.0021`).** `Agent.workspace` is set on every create (`POST /api/agents/` with `workspace_id`, else the active workspace; `project_id` optional), `Agent.project` is optional and SET_NULL, and an agent's name is unique within its workspace in any case (`UniqueConstraint(Lower(name), workspace)`; the upgrade renames later duplicates "<name> (2)"). "Runs on" (`box_id`) must be a box of the workspace and only an agent with no project has one; changing it re-pins that agent's QUEUED units, running ones finish where they are. `GET /api/agents/providers/` and `/models/` take `project_id`, else `workspace_id` + `box_id`. `DELETE /api/devtools/projects/{id}/` takes `?agents=delete|detach` and answers `409 {detail, agents: [{id, name}]}` when the project has agents and no choice was given. `agentbuilder.Skill.workspace` is set, `project` optional (SET_NULL); `GET/POST /api/agent/workflow/skills/` take `workspace_id` or `project_id` (its workspace) or neither (the active one), and the default skills are seeded once per workspace.
- **H8 `login` under the LLM proxy.** With `VARIC_BOX_LLM_PROXY` on, a server box is never handed a vendor key or a model server's token: `login.key` is a job token (`vjt_…`, revoked with the unit) and `login.base_url` Varic's `/llm/<vendor>` URL; for `endpoint`, `login.endpoint` is `{base_url: …/llm/endpoint, token: vjt_…}`. The box applies `base_url` to its CLI (`agents_core.login.from_key`). "This computer" is unchanged: its login is direct. A send to a team agent whose workspace has no box at all is `409` "This workspace has no box to run agents yet — add one in Boxes."; a trigger's turn fails with that sentence.
- **H8 `folder` — where an agent turn works.** With a project: on "This computer", the project's own folder (`folder` = its path); on a server box, `folder` is `''` and the box works in a clone of the project's repo it keeps per agent (`<workspace_root>/<project_id>/agents/<agent_id>`, from `github_repo` / `github_token`). With no project: `folder` is `''`, `project_id` null, no repo or GitHub token, and the box works in a scratch folder of the agent's own, `<workspace_root>/agents/<agent_id>/work`, made on first use beside its chats and memory (`host_agent/agent_unit._workdir`). The login is the work's credential scope under D3: the project's, else its workspace's; the workspace's alone with no project.
- **`clone` / `purge` units (a project moving boxes, `devtools/box_move.py`) are PINNED** to one box (`HostWork.pinned_to`) — with work that has no project, the only units that do not follow `project.box` at claim time. Every box may claim them whatever its `work_kinds`, and no model key is required. A `clone` result carries `detail.head` (the commit now in `<workspace_root>/projects/<id>/ref`); without it the clone failed. Additive: an agent that never sends `clone,purge` in `kinds` is never handed one, so `HOST_PROTOCOL_VERSION` does not move.
- **The claim runs under advisory lock `5_000_001`.** Not 4_000_001: that is already the MERGE key (`api/runner_merge.py`, `api/streams_adopt.py`). Inside the lock: refuse if the box is disabled, refuse a kind it does not accept, refuse below the disk floor, **count in-flight units against `WorkerHost.max_concurrent`** (agent turns are outside it, with their own `AGENT_SLOTS = 4`), then `SELECT … FOR UPDATE SKIP LOCKED` the oldest queued unit across the projects it may serve. Ships at 1 and is tested at 1 **and** 2, so N>1 is a config change rather than a re-derivation of in-flight accounting inside the lock.
- **D3 — the model credential comes from the PROJECT, else its WORKSPACE, and never from anywhere else.** One resolver (`devtools/credresolve`: `anthropic_key_for`, `subscription_token_for`, `model_keys`, `model_key`, `chatgpt_auth_for`) answers every key read, per provider: the project's own key, else the key saved for its workspace (`WorkspaceCredential`, and for Anthropic a `Connection` with `project` NULL), else nothing. **Never a key from the server's own environment:** `config/settings_common.VENDOR_KEY_ENV` (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, the Gemini/Google keys, …) are dropped from the process at startup, and the runner drops them as its CLI starts (`runner/envkeys.py`). **On the desktop profile** (local work) the rungs are: the project, then this computer — "just me", the local backend's own workspace row — then the active hosted workspace's TEAM keys, spent through the hosted LLM proxy on a member pass (see Team pass), never the key. The Claude subscription and the ChatGPT sign-in are "just me" only: hosted stores neither (`MODEL_ACCESS_SUBSCRIPTION_STORE`, `PERSONAL_LOGINS_STORE` off — a ChatGPT sign-in at workspace or project scope is a `400`), and hosted refuses a project create with `execution_mode='local'` (`400`): a local project's record never reaches it. Nothing means the unit STAYS QUEUED with `error_kind='no_credential'` and a sentence naming what is missing; the claim moves on to the next candidate, and adding the key — to the project or to the workspace — is all it takes to start it. varic never spends ANOTHER project's key, not even a sibling's in the same workspace, and never another workspace's. Work with no project resolves the workspace's keys alone. This holds for every kind alike — setup, tickets, scans, chat and agent turns (H8); the agents-only exception that `Workspace.agent_keys_enc` used to be is folded into the workspace rung (migration `devtools.0161`), so on upgrade those keys become every project's to spend — accepted by the owner. An unpinned project infers its VENDOR from its own keys while it spends its own and holds any, and from the workspace's only on workspace AI or when it holds none: a workspace key never flips its vendor. Any active member of the workspace manages its keys (`/api/devtools/workspaces/{id}/ai-keys/`); a project's own keys (`/projects/{id}/credentials/`) are its override. A project set to its workspace's AI (`Project.ai_source = 'workspace'`, Settings › AI) skips its own rung for every MODEL credential — keys, subscription, ChatGPT sign-in, model server — and keeps its GitHub identity; never chosen, it reads as `own` when it holds a key and spends exactly as before. The model server a unit dials resolves on the same two rungs (`credresolve.server_for`): the project's own, else the workspace's (`/api/devtools/workspaces/{id}/endpoint/`, any member). H6 therefore never answers `200` with an empty key, and it derives the project from the WORK ROW rather than from a parameter — holding a box token is not a licence to read every project's secrets one id at a time.
- **Chat belongs to the workspace and is PRIVATE to its author until shared (R560, migration `devtools.0162`).** `DevToolsConversation.workspace` is required, `project` optional (NULL = the workspace AI Chat), `owner` is the author and `visibility` is `private` | `shared`. Any active member of the workspace may READ a shared chat and COPY it (`POST /api/devtools/workspaces/{id}/conversations/{cid}/copy/` → a new private chat of the copier's, same project, messages copied); only the author posts to it, renames, pins, deletes, shares or unshares it — anyone else gets `403` on a shared chat and `404` on a private one, whose existence is not theirs to learn. A project's chats keep their routes (`/api/devtools/conversations/?project_id=`, `/chat/stream/?project_id=`); a chat with no project uses `/api/devtools/workspaces/{id}/conversations/` (list, `{cid}/messages/`, `{cid}/`, `{cid}/toggle-pin/`) and `/api/devtools/workspaces/{id}/chat/stream/` + `/chat/stop/`, and spends the workspace's keys under D3 with no repo, box or code tools; `share/` and `unshare/` live on the same workspace path for every chat. Deleting a project deletes its chats.
- **Integrations connect once per workspace (R562).** A connection (`agentbuilder.Connection`: Slack, GitHub, MCP sources, databases) made anywhere is the workspace's own row (`project` NULL, `workspace` set) — `POST /api/agent/workflow/connections/` with `workspace_id`, else the project's workspace, else the active one — and every project in it, and every project-less agent and chat, uses it. `GET /connections/?workspace_id=` lists the workspace's rows; `?project_id=` lists the workspace's plus any row the project still holds of its own (made before this), which acts ahead of the workspace's for the same integration, for that project only (`devtools/connection_scope.py`: `visible`, `first`). Never a sibling project's row, never another workspace's. Any active member changes or removes a workspace row; a project's own row stays its owner's. Add to Slack starts with `?workspace_id=` (`/slack/oauth/start/`), the agent forms read `GET /api/agents/slack/?workspace_id=`, and the catalog is also served at `/api/devtools/workspaces/{id}/integrations/catalog/`. A workspace's Slack fires a project's Slack workflow only when exactly one project in the workspace uses it; its agents answer in every case. The GitHub App grant and the repo a project uses stay per project (`/github/link-repo/` writes the project's own row): a workspace's GitHub row is a token every project without its own resolves through D3, and binds no repo. **That row is also a read-only CHAT source** (`devtools/chat_sources.py` `github_for`; tools in `agentbuilder/integrations/github_chat.py`): a chat turn in the scope — a project's or the workspace's — is offered it behind the same `sources` / `source_tools` / `source_call` catalog as a dialled source, ticked by its connection id in the send's `sources` like every other row, and reported in the done frame's `sources` (`used`, `calls`, `unreached`) in the existing shape; no payload changes. Eight fixed GETs (repositories, directory, file, README, code search, commits, open pull requests, open issues), never a model-supplied URL. Chat only: a workflow step's resolver (`agentbuilder/agent_sources.py`) never offers it.
- **"This computer" (the desktop profile's box, `WorkerHost.this_computer`) speaks H1 and H3–H6 as a box and is never a server.** Its token is minted only by `POST /api/devtools/host/local-box/` (header `X-Varic-Host-Token`, the app's own token; the route exists only where that setting does) → `[{box_id, token}]`, after making a "This computer" box for every workspace that has none (so an agent with no project can run here before any local project exists): a NEW token per call, the old one dead at once (no `previous_token_hash`), `work_kinds=['setup', 'agents']` (an agent turn runs in the project's folder, or with no project in its scratch folder: H8's `folder`), and every unit the last agent held ended as lost — so the app calls it only when it has no live agent. Additive, to this box ONLY (a server box is sent the defaults): `NextWorkOut.repo_path` and `.auth_mode`; `HostCredentialOut.repo_path`, `.auth_mode` (`'subscription'` | `'api_key'`) and `.oauth_token`. The credential is the project's own, direct (no LLM proxy between two processes on one machine, no GitHub token): `oauth_token` set and `anthropic_key` `''` for `'subscription'`, the reverse for `'api_key'`. **No secret rides the claim** here either: `oauth_token` is on H6 only. D3 follows the choice: a subscription project with no token stored stays queued by name. Its model credential follows D3's desktop rungs: the project, then just me, then the team's through the proxy. A check-in from this box never cuts the workspace over, it is never the default box, never derives a process unit, never claims `clone`/`purge`, and is in no box list. `HOST_PROTOCOL_VERSION` does not move.
- **The runner fetches `/runner/credentials/` once per run, per scan and per merge** (`services/runner/main.py`, `scan.py`, `mergecell.py`), so switching a project's `model_access` applies to its NEXT job; one already running finishes on what it was handed.
- **Process units (`tickets`, `rulebook_scan`) are DERIVED at claim time, never enqueued** (`devtools/host_demand.py`). With nothing queued, a box is handed one for one of its own projects only when `VARIC_BOX_EXECUTION` is on, it sent `protocol=2`, its workspace has `runs_on='box'`, the project is `project.box = host`, no unit of that kind is active for the project, and there is work a runner could claim: for tickets the SAME predicate `/runner/next-job-v2/` claims with (`devtools/ticket_claimability.py`: soft delete, credential gate, `GLOBAL_CAP`, prerequisites, lanes); for scans `/runner/next-scan/`'s refusals. A unit does not start within 60s of the last one of its kind ending, and a runner that exited idle is not restarted until a ticket is queued after it left. The unit is a supervised `varic-runner` process that claims over `/runner/*` with the project's token from H7.
- **H4 is the only heartbeat.** Every progress post extends the lease; two endpoints where one does the job is two contract surfaces and two ways to disagree about liveness. `seq` is monotonic per `work_id` and the server drops `seq <= frame_seq`, so a retry after a blip is idempotent. Frames append to a bounded tail on the row; the full log rides the result. A process unit's frames are the runner's redacted stdout tail, and `WorkProgressIn.alive` (default `true`) says whether its process is still up. `WorkResultIn` gains `{ exit_code, signal, idle }`: `ok` with a clean exit (or `idle`) ends the unit `done`; a non-zero exit, a signal or `error_kind='cancelled'` ends it `failed` and releases whatever its runner held. **Additive, 2026-12-11:** `error_kind='oom'` (the runner's unit ended `Result=oom-kill`, or was SIGKILLed while its slice's `oom_kill` count rose) carries `detail.memory_limit` (`'5G'`, `''` when unknown); every ticket its runner held ends `oom` and blocks at once with a sentence naming the limit and how many others it was running, instead of the requeue-once `box_lost` path. `WorkProgressOut` carries `{cancel, lease_seconds}` — the Stop button's channel: a setup box turns it into the agent's cancel Event (refused shell calls from the next command boundary), a process unit's box stops its runner. **Additive, 2026-09-27 (interactive box setup):** `NextWorkOut` gains `note: str = ''` and `approve: list[str] = []` (what the person typed and the commands they said yes to, from `HostWork.params`); a setup unit's frames are the agent's events and the server numbers each one `i` as it lands; `WorkResultIn` gains `frame: dict = {}` (the laptop's terminal frame, `setup_core.frames.done_frame`) and accepts `error_kind='stopped'` for a run a person stopped before it verified. `/setup/status/` on cloud reports `can_stop: true` and `sandboxed: true`; `/setup/capture/` accepts the laptop's `stop`/`replace`/`approve`/`note` plus `follow`/`work_id`/`since`/`started` (the watch's hand-over). An older box ignores the new fields and keeps working. **Additive, 2026-09-27 (box setup e2e fixes):** a setup result post is retried through a transport failure or a 5xx for up to 9 minutes (under the lease); a 4xx is an answer and is not retried. `/setup/status/` on cloud gains `asks` (the last run's open questions, until a press claims the slot). `POST /workspaces/{id}/boxes/{box_id}/install-command/` returns the box's LIVE unused command unless `?fresh=true` ("Get a new command"), which replaces it; enrolling a replaced command answers 409 with "replaced by a newer one".
- **A write to a unit this box no longer holds is `409`, never `404`.** The unit usually exists and has moved on — reclaimed by the sweeper, already answered, or never this box's — and a box that lost its lease and came back must not overwrite the answer that replaced it.
- **The lease is READ.** `devtools.tasks.reclaim_stale_work` (every 60s, `provisioning` queue, beat row created by migration `0126`) ends an expired `running` unit through its kind's `on_lost` (`devtools/host_work_kinds.py`: setup fails `host_lost`; a `tickets` unit fails `host_lost` and each ticket its runner held is re-queued once — the job ends `box_lost` — and a second `box_lost` blocks the ticket with a sentence on the board; a `rulebook_scan` unit expires the scan's lease so `reclaim_stale_scans` applies its own 5-attempt ladder), and NAMES a `queued` unit that no live box can serve (`no_host`) without failing it — a box coming online tomorrow should still pick it up.
- `HOST_PROTOCOL_VERSION` is **2** and **neither `CONTRACT_VERSION` moves**: the runner speaks `/runner/*` exactly as before, and no desktop shape changes.

### Team pass — local work spends a team key it never sees

A member's desktop app mints a pass on hosted and hands it to its own local backend; local work then calls the vendor through hosted `/llm/` with the pass. No project, folder or local identifier is sent: hosted never learns of local projects.

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| T1 | `POST /api/devtools/workspaces/{id}/team-pass/` | by the shell, on sign-in, switch, every 60 min and when back online | session, active member | → `TeamPassOut {token, prefix, vendors, base_urls, expires_at, spend_cap_usd, workspace{id,name}, server{models, embedding_models, tool_support, compat, checks, fingerprint}, harness{id, name, worker_model, review_model, …}, harness_rev, github{connection_id, name, usable, state, url, rev}, projects{list_url, read_url}}` (projects: the two T5 addresses chat on the desktop lists and reads the team's projects at, `{}` from an older server, never a project; github: the workspace's GitHub as chat on the desktop may read it through T4, `{}` with none, never its token; the shell mints again when `github.rev` differs from `WorkspaceOut.github_rev`, one server-side hash, `team_github.rev`; server: the team model server's listing, never its address or key; harness: the workspace's default harness, a built-in or a team harness, `{}` with none; `harness_rev`: what it runs, hashed, `''` with none). The shell mints again when the default harness id it reads changes, when `harness_rev` differs from `WorkspaceOut.harness_rev` (the default was edited in place; one server-side hash, `team_pass.harness_rev`), or when the server's `fingerprint` differs from the `listing` a read of `GET /workspaces/{id}/endpoint/` answers (one server-side fingerprint, `team_pass.fingerprint`). **Release order: hosted first, then the desktop shell (contract 22)** — a shell on an older hosted gets passes with no `server` or `harness_rev`, lists no team models and does not re-mint on the listing or on an edit of the default, `Cache-Control: no-store` · `403` not a member · `429` too many mints · `404` on the desktop profile |
| T2 | `DELETE /api/devtools/workspaces/{id}/team-pass/` | on sign-out and switch | session, active member | → `{revoked}` — every pass the caller holds there · `404` on the desktop profile |
| T3 | `GET /api/devtools/this-computer/` | the desktop page | session | → `{workspace, team: {online, vendors, reason, expires_at, github: {id, name, usable} \| null}}` — never the pass; `github.id` (`team-<connection id>`) is what the Sources picker ticks · `404` on hosted |

- **The pass** is a `JobLlmToken` with `kind='member'` (`vmp_…`, sha256 at rest, `user` set, no `host_work`, no `project`; migration `0166`). `vendors` = the providers the workspace holds a TEAM key or model server for, of those `/llm/` carries. At most 2 live per member and workspace (a third mint revokes the oldest), 30 mints an hour, 12 h TTL. Spend cap $25 per member per workspace over the last 24 h, summed across every pass the member held (`llm_tokens.spent`): a fresh pass is not a fresh budget.
- **The push** is local only: `POST /api/devtools/host/team-pass/` (header `X-Varic-Host-Token`, like `local-box`), body `{workspace:{id,name}, pass: TeamPassOut | null, reason: '' | 'offline' | 'signed_out' | 'not_member'}`. The local backend holds the pass in process memory, never on disk; local projects and agents tag themselves with the pushed workspace and spend only its pass.
- **`/llm/` (boxlink)** takes a job token or a pass. A pass is checked per call against an ACTIVE membership (no cache: leaving the workspace stops it at once), is rate-limited per member and workspace (`m<user>:w<ws>`), and may hold 8 open streams. Vendors (`boxlink/llm_routes.py`): `anthropic` (`v1/messages[/count_tokens]`), `openai` (`v1/responses`, `v1/chat/completions`), `google` (`[v1beta/]models/<m>:generateContent|streamGenerateContent|countTokens`, key in `x-goog-api-key`, any `key=` dropped), `openrouter` (`v1/chat/completions`) and `endpoint` — the team's model server, behind the same address guard as chat (`v1/messages`, `v1/chat/completions`). Base URLs: `<PUBLIC_APP_URL>/llm/` + `anthropic`, `openai/v1`, `google`, `openrouter/v1`, `endpoint`. Bodies are never logged or stored; each call leaves one `LlmProxyUsage` row naming the member and the workspace, never a project.
- **T4 — `POST /llm/github/read` (boxlink, `boxlink/github_read.py`)**: the desktop's AI Chat reads the repositories the workspace connected on its Integrations page. `Authorization: Bearer <pass>`, body `{tool, args}` → `{text, is_error}`. `tool` is one of the eight fixed reads of `agentbuilder/integrations/github_chat.py`; the body never carries a URL, a path prefix or a method, and the workspace's GitHub token never leaves the server. A member's pass only (a job token: `403`), checked per call against an ACTIVE membership and counted in the member's own rate bucket, as `/llm/` does. `400` not one of the reads · `401` the pass is unknown, expired or revoked, or the member left · `409` the workspace has no GitHub, or it is switched off or refused (the words name the remedy) · `429` the bucket. On the desktop, chat offers it only when this computer has no GitHub of its own (`devtools/chat_sources.py` `github_for`), under the id `team-<connection id>`; a workflow step is never given it. **Release order: hosted first, then the desktop shell (contract 22).**
- **T5 — `GET /llm/projects` and `POST /llm/project/read` (boxlink, `boxlink/project_read.py`)**: the desktop's AI Chat lists the workspace's cloud projects beside this computer's and reads a ticked one's code on ITS box. `Authorization: Bearer <pass>`. `GET` → `{projects: [{id, name, repo, online}]}` — exactly `devtools/chat_projects.readable` for the member (in the workspace, not deleted, with a box). `POST` body `{project: <id>, tool, args}` → `{text, is_error}`; `tool` is `read_file {path}`, `grep_code {pattern, extension?, path?}` or `head {}` (the checkout's sha as `text`), run by the project's own `box_code` reader, which confines every read to the checkout. A member's pass only, checked per call against an ACTIVE membership and counted in the member's rate bucket, as T4. `400` not one of the reads · `401` the pass · `403` a job token · `404` a project the pass may not read · `429` the bucket. On the desktop the rows are `project-team-<id>` (`devtools/team_projects.py`); a server that does not answer is named under the list and the turn runs on the rest. **Release order: hosted first** — a desktop on an older hosted gets a pass with no `projects` and lists none.
- **C4 on the desktop profile** serves `llm_base_urls` for the team-sourced vendors, so the runner points those CLIs at the proxy with the pass.

---

### Team harnesses — a harness the workspace holds

A custom harness is one person's (`owner`) or one workspace's (`workspace`, a TEAM harness: no owner, so a member leaving never deletes it) — never both (`harness_one_holder`). Every active member sees, changes and deletes a team harness, the rule the team's AI keys follow (`devtools/harness/scope.py`). Team harnesses live on the Varic server alone; a desktop reads the team's default off its pass (T1).

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| H1 | `GET /api/devtools/harnesses/` | every harness and model picker | session | `?project_id` \| `?workspace_id` → `HarnessListOut`; with a `workspace_id` the caller is an active member of, `harnesses` also holds that workspace's team harnesses (`HarnessOut.team: true`). Any other workspace's are never listed; the list stays `200` |
| H2 | `POST /api/devtools/harnesses/` | Settings › Harness, "＋ New harness" | session | `HarnessCreate`; with `workspace_id` → a team harness of that workspace (`team: true`) · `404` not an active member, and on the desktop profile (it holds none) |
| H3 | `PUT /api/devtools/harnesses/{harness_id}/` | the harness editor | session; a team harness: any active member | `HarnessUpdate`, `?workspace_id` (optional: the row must be that workspace's) → `HarnessOut` · `404` not the caller's to see · `400` a built-in |
| H4 | `DELETE /api/devtools/harnesses/{harness_id}/` | the harness library | session; a team harness: any active member | `?workspace_id` (optional, as H3) → `{ok}` · `409` "It is the team’s default — choose another first." · `409` assigned to a project · `404` · `400` a built-in |
| H5 | `PATCH /api/devtools/workspaces/{id}/` | Settings › Harness, Save | session, active member (a rename: an admin) | `{harness_id}` — a built-in or a team harness OF THIS workspace, from any member; `''` clears it → `WorkspaceOut {…, harness_id, harness_name, harness_rev}` · `400` a private harness, whoever asks ("Make it a team harness to use it for everyone.") or an unknown id |

**Release order: hosted first, then the desktop shell (contract 22).** The shell reads a workspace's team harnesses (`cloudRead('teamHarnesses')` → H1) and makes, changes and deletes one on the active workspace (`team-harness-create` / `-update` / `-delete` → H2–H4, each naming the workspace); a shell on an older hosted lists none and its create is refused.

### Providers — the one registry

Every AI provider the app offers, and how each one connects, is one entry in
`services/backend/devtools/providers.py` (`REGISTRY`); the app's copy is generated from it
(`infra/scripts/gen_providers.py` → `apps/frontend/src/providers/registry_gen.ts`, drift fails
`--check`). A personal plan (Claude subscription, ChatGPT sign-in) is offered only "just me, on
this computer" and on a project that runs here; `hidden` keeps a provider off every screen while
its plumbing stays (none is hidden today: OpenRouter was, until it was switched on 2026-12-05).

`live_models` marks a gateway (OpenRouter): its models are typed and looked up live at that
fixed, public address and never listed in the catalog. P2 and P3 exist for such a provider alone
(`404` for any other), and nothing keys on a provider's name.

`decides.rank` orders the Decisions APIs Automatic tries (`providers.deciders`, served on the
project as `decision_options`): a vendor's own first, a gateway last (`providers.LAST`).

`GET /api/devtools/harnesses/` tells each picker which runtimes its surface runs on this server:
`chat_runtimes` (AI Chat) and `agent_runtimes` (a workflow agent step). Each is a list of catalog
runtimes plus, by its own id, every gateway (always served -- there is no switch). Both are
read off the gate that refuses the work, so the picker and the route cannot disagree.

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| P1 | `GET /api/devtools/providers/` | every connect surface | session; `?project_id` a project's reader, `?workspace_id` an active member | `?project_id` \| `?workspace_id` \| `?local=true\|false` (a project not yet created) → `{scope: 'team'\|'just_me'\|'project'\|'', providers: [{id, label, methods, connected?, key?}]}` — visible providers only. `key` (a project or a workspace scope, a provider an API key connects): `{whose: 'team'\|'mine'\|'project'\|null, tail, refused}` — the key work there WOULD spend by D3's order, never the key. `mine` is just me, on this computer; `tail` is `sk-or-…abcd`, `null` with no key and for a team key spent through Varic on a pass (`whose: 'team'`) or a sign-in; `refused` is the vendor's last Check now of that stored key answering no |
| P2 | `GET /api/devtools/providers/{id}/models/` | the model picker, once per open | session, any signed-in member | — → `{models: [{id, name, vendor, context, price_in, price_out, free}], source: 'live'\|'cache'\|'unavailable', fetched_at}` — the WHOLE list (the picker filters as the user types), newest first: models that call tools and answer in text, under the provider's own id (`anthropic/claude-sonnet-4.5`; stored as `<provider>/` + it), ids that cannot be stored dropped. `context` in tokens; prices in dollars per million tokens, `null` where the provider names none; `free`: both prices 0 or the id ends `:free`. Read with no key, kept 15 minutes; a failed refresh serves the last good list (`cache`), and with none `{models: [], source: 'unavailable', fetched_at: null}` — always `200` |
| P3 | `GET /api/devtools/providers/{id}/used/` | the model picker's "Used before" | session; `?project_id` a project's reader (its workspace), `?workspace_id` an active member; anyone else `404` | → `{models: [{id, last_used_at}]}` — the newest 8 models the workspace ran work on, newest first. Written when a run SUCCEEDS, never on a pick (`provider_models.record_use`; 50 kept a provider). On the desktop app the list is this computer's, per hosted workspace |
| P4 | `POST /api/devtools/workspaces/{id}/ai-keys/{provider}/check/` | AI providers → Check now | session, an active member | — → `{ok: true\|false\|null, at, error}` — the vendor's answer for the workspace's own key, kept (`WorkspaceCredential.provider_checks`) and read by P1's `refused`; `null` is "could not be asked". `400` when the workspace holds no key of it. Saving or removing the key forgets the answer |

---

### MCP sign-in — connect a server by signing in on its own page

MCP authorization (PKCE S256, dynamic client registration, RFC 8707 `resource`; no `scope` is
sent, the vendor's consent screen decides). The paths say `connections/oauth`, never `mcp`:
the UI keeps that word to the Sources door. Redirect URI: `{PUBLIC_APP_URL}/api/agent/workflow/connections/oauth/callback/`;
on the desktop profile `http://127.0.0.1:{VARIC_PORT}/…` (`agentbuilder/mcp_oauth/urls.py`).
Tenancy as every connection route: a row the caller may change, else `404`.

| # | Method + path | Called by | Auth | Request → Response |
|---|---|---|---|---|
| M1 | `POST /api/agent/workflow/connections/oauth/start/` | Connect / Reconnect / Try again | session, active member | `{conn_id? \| preset_id? \| url?+name?, project_id?, workspace_id?, desktop}` → `{conn_id, authorize_url, error_code}`; makes the row when there is none (`integration='http'`, `public_config {transport, url, preset?, auth:'oauth'}`), a second one of a preset named `Sentry 2`; `authorize_url` `''` with `error_code` `refused_address` \| `other` when the vendor could not be asked · `422` a taken name or a refused address |
| M2 | `GET /api/agent/workflow/connections/oauth/callback/` | the vendor's redirect | none (signed state, 15 min, single-use nonce, the initiator's session; the desktop profile exempt) | `?code&state&iss` \| `?error` → `302` to `/devtools?tab=integrations&signin=connected\|error&conn=<id>&code=<error_code>`; from the desktop app `/sign-in/return?signin=…&code=…`, or `/open` on success from its cloud view; a signed-out system browser from the cloud view → `/sign-in/finish?…`, which comes back once with `resumed=1` |
| M3 | `GET /api/agent/workflow/connections/{id}/oauth/status/` | the row, every 2 s while waiting | session | → `{state: waiting\|connected\|needs_sign_in\|expired\|error, reason: ''\|expired\|left\|moved (needs_sign_in: the address changed), connected_by_name, connected_by_you, connected_at, error_code}` |
| M4 | `POST /api/agent/workflow/connections/{id}/oauth/disconnect/` | the row's Disconnect | session | → M3's shape; revokes at the vendor (best effort), forgets the tokens, keeps the row. `DELETE /connections/{id}/` does the same first |
| M5 | `POST /api/agent/workflow/connections/{id}/oauth/cancel/` | the waiting row's Cancel | session | → M3's shape; forgets the sign-in in progress, keeps any grant |
| M6 | `POST /api/agent/workflow/connections/oauth/probe/` | the by-address form, before Save | session | `{url}` → `{needs_oauth}`: the server answered an `initialize` with `401` and a `WWW-Authenticate … resource_metadata=` challenge |

The catalog's presets (`/api/devtools/…/integrations/catalog/`) carry `auth_modes`
(`['oauth', 'token']` for Sentry, `['token']` by default). A run's `sources` event names a
sign-in row's `not_reached` entry with its connection `id`, additive.

---

### Chat context — how full the picked model's window is

A chat's history is sized against the window of the model picked for each turn
(`devtools/chat_context.py`, `chat_compress.py`), counting the WHOLE prompt: the turn's
instructions and tools plus the history. Under the threshold the history goes word for word;
over it, all but the newest part is summarised into the stored summary (a status frame
`Compressing the conversation…` comes first). Raw messages are never deleted, so a model with
room for the whole history is sent it again. `context` is `{used, window, threshold, model,
model_label, compressed, compressed_pending, can_compress, compress_block}`: `used` and `threshold` are both
whole-prompt sizes (`threshold` = window − the turn's reserve, the history capped at 200k);
`window` null when nobody says; `model_label` the name the model picker shows;
`compressed_pending` true when summarised since the last reply's measured count (`used` is
then an estimate); `compress_block` null when Compress now can run, `'short'` when too little
has been said, `'minimal'` when the history is already as small as this model allows (already
summarised, or its instructions and tools fill the room). The chat stream's done frame carries `context` as its LAST key, and the
transcript (`…/messages/`) carries it for the conversation's own model (null when it cannot be
worked out). A project's chat answers on its project's routes (`?project_id=`); the
workspace's own chat (no project) on the workspace's — a project's chat is a `404` there.

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| X1 | `GET /api/devtools/conversations/{id}/context/` | model picker, before a send | session, a reader of the chat | `?project_id&model` (default: the chat's own) → `{context, action: 'compress'\|'restore'\|'none'}` — what sending to that model does to the history; `{context: null, action: 'none'}` when it cannot be worked out |
| X2 | `GET /api/devtools/workspaces/{id}/conversations/{cid}/context/` | as X1, the workspace's own chat | session, a member who may read it | as X1 |
| X3 | `POST /api/devtools/conversations/{id}/compress/` | Compress now | session, the chat's author | `?project_id` → `{context}` · `409` too short to summarise, a reply still being written, the summary failed, or a shipped workstream's chat (read-only) |
| X4 | `POST /api/devtools/workspaces/{id}/conversations/{cid}/compress/` | as X3, the workspace's own chat | session, the chat's author | as X3 |

---

### The release a server is — the desktop app's version check

ONE version for the server, its boxes and the desktop app (the repo root's `VERSION`, served by
`services/backend/core/release.py`). On the root API (`config/urls.py`, rulebook §API), both
profiles. **Exactly this path, trailing slash, no redirect**: the desktop asks with
`redirect: 'error'` (`apps/desktop/lib/server.js` `version()`), so a moved or redirected route
reads as "this server names no version".

| # | Method + path | Called by | Auth | Response |
|---|---|---|---|---|
| V1 | `GET /api/version/` (also `HEAD`, `OPTIONS`) | the desktop app (title-bar server chip; the connect check, and from PR D its update/block decision), web Settings → Account "Server version", the ops console header | none — anonymous, before sign-in | `200 {version: "1.5.2", min_app_version: "1.5.0", api_contract: null, shell_contract: 21, runner_contract: 3}`, `Cache-Control: public, max-age=60`, never a `Set-Cookie` (`config.middleware.Cookieless`) · `503 {detail: "Version unavailable"}`, `Cache-Control: no-store`, while `VERSION` is missing or malformed (the `core.E001` system check fails the boot too) |

- `version`: the release, semver (`x.y.z`, optional `-pre`). `min_app_version` = `<major>.<minor>.0`
  of it: an app older is refused by the app itself, as is an app newer than `version`.
- `shell_contract`: `SHELL_CONTRACT_VERSION` below, held equal by `test_contract_surface.py`.
  `runner_contract`: the runner↔backend counter below. `api_contract`: always `null` (nothing
  versions the customer API apart from the release).
- Adding a field is additive; removing or renaming one breaks every installed app.
- A workspace's box rows (`GET /api/devtools/workspaces/{id}/boxes/` and every response embedding
  one) carry `agent_version`, `server_version` and `version_state` (`match` | `differs` |
  `incompatible` | `unknown`, `core.release.skew`), additive. The ops console's `GET /ops/boxes`
  carries `version_state` per box and `server_version` + `versions_differ` on the fleet.

## Versioning policy

**`CONTRACT_VERSION` is TWO independent counters, not one.** They are spelled the same and version different things; do not "fix" the difference by making the integers equal.

| Counter | Constant | Versions | Bumped when |
|---|---|---|---|
| **Runner ↔ backend** | `backend/devtools/api/__init__.py:CONTRACT_VERSION` (**3**) | the backend's runner-facing HTTP surface | a breaking change to that surface |
| **Shell** | `apps/desktop/main.js:SHELL_CONTRACT_VERSION` + `infra/scripts/release-ui.mjs:CONTRACT_VERSION` (**22**) | what the desktop shell can load; it is the **OTA version ceiling** | a shell release whose UI an older shell must not load — OTA refuses a UI bundle whose `contract_version` is above the shell's |

- **Shell 20:** the UI calls `cloudRead(kind)` (the shell's read-only, allow-listed team reads: `projects`, `agents`, `aiKeys`, `workspace`) and `cloudProjectWrite({action:'activate'})`; a shell at 19 has neither, so OTA refuses this UI to it.
- **The shell pair IS a lockstep:** `apps/desktop/main.js` and `infra/scripts/release-ui.mjs` must carry the same number, or a signed UI bundle is refused at install by shells that are current. Asserted by `infra/scripts/tests/test_contract_surface.py::TheShellPairAgrees` and checked again by `infra/scripts/release.sh`. The number has no twin in the Python: the desktop's backend ships inside the same `.dmg`, built from the same commit.
- **The runner↔backend counter is not in that lockstep** and nothing compares the two.
- **A field that is unsafe to IGNORE is breaking, even when it is additive and defaulted.** The usual additive-is-free rule assumes a client that drops an unknown field still behaves correctly. `NextJobOut.base_branch_is_user_owned` (FB-27/FB-30) breaks that assumption: dropped, the runner treats a branch the user owns as a varic-minted one and `git worktree add -B` **resets it**, orphaning their commits. Because the runner never reads `contract_version` at all, the control plane withholds such work from any runner that has not advertised `?caps=user-branch`. Prefer the capability handshake to the integer whenever "ignored" is worse than "refused".
- **Bump on any breaking change** to the runner-facing surface (a removed/renamed field, a changed required request shape, a new mandatory endpoint). Additive, defaulted fields (like `execution_mode` was) are **non-breaking** and do NOT require a bump.
- The version rides the claim (`NextJobOut.contract_version`) so a client can **detect skew** against the backend that answered it.
- Both numbers are independent of the backend's database schema (Django migrations). Do not couple them.

---

## The implementation

One: the Django backend (`backend/devtools/api/`). When this doc and the code disagree, the code is authoritative and this doc is the bug. It runs on two profiles and serves this surface on both:

1. **Hosted** — `config.settings`, Postgres, celery.
2. **Desktop** — `config.settings_desktop`, one SQLite file, on `127.0.0.1` inside the desktop app.

## Conformance

Two checks, both against the one implementation:

1. **The contract surface, static.** `infra/scripts/check_api_parity.py` check B reads every `` `METHOD /api/...` `` row in the tables above and requires a backend route decorator for that path **on that method**. `infra/scripts/tests/test_contract_surface.py` runs it, pins the rows the table is known to hold (so a table that stops parsing is red, not empty), and asserts the shell pair agrees. Both run in `infra/scripts/preflight.sh`. What it cannot see: request bodies, response shapes, status codes, auth.
2. **A real runner, end to end.** `infra/scripts/e2e_desktop_backend.py` boots the backend on its desktop profile the way the app does and runs the real runner against it with a stub `claude`: a rulebook scan, one ticket to `done`, a clean quit. In preflight.

**Profile differences on this surface:**

- **C9 `next-scan`** answers `204` for a LOCAL project that does not run on the answering machine. The desktop profile serves it for a project whose folder is on its own machine (`local_box.runs_here`); the runner it serves has `VARIC_LOCAL_REPO` set, scans the folder without fetching or switching branch, and sends C11 `head_commit` as HEAD — `<sha>-dirty` when the folder holds uncommitted work. Same shapes, no version bump.
- **`RunnerCredentialsOut.oauth_token`** is served only where `MODEL_ACCESS_SUBSCRIPTION_STORE` is on (off on hosted, on in the desktop profile) — see C4.

**Treat any new runner→control-plane call as a contract change** that the backend and this document absorb together.
