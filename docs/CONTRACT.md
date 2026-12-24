# Control-plane contract — worker boxes, the desktop app and the customer API

**Status:** LIVE. Source of truth for the HTTP surfaces clients in the field depend on: the
worker-box surface (H0–H9, `/llm/`), the customer API rows below, and the release a server
names (V1). There is one implementation, the Django backend (`services/backend`), on two
profiles (hosted and desktop). Versions: `HOST_PROTOCOL_VERSION` (**2**, the box surface), the
shell pair (`apps/desktop/main.js`, `infra/scripts/release-ui.mjs`, **24**) and the extension
contract (**1**) — see [Versioning policy](#versioning-policy).

---

## Why this document exists

Worker boxes, the desktop app and the Chrome extension deploy on their own schedule, so the
surfaces they call are a promise to code already in the field and must be **frozen and
versioned**. This file is that freeze. Endpoints are referenced by **symbol**, not line number —
line numbers drift; symbols don't.

---

## Customer API notes

Additive, defaulted fields on the customer API; an older client ignores them.

- **Issue trackers.** `GET/PUT /workspaces/{id}/naming/` carries `issue_tracker` (an `integrations.tracker` id, or `''`; one not connected is a 422 `field: issue_tracker`), `issue_tracker_scope` (where new issues go: a Jira project key — `site/KEY` allowed, or empty — a Linear team, a repository; required for a non-GitHub tracker, 422 `field: issue_tracker_scope`), read-only `trackers` `[{id, name, scope_label, scope_help, ops}]` (the connected ones) and read-only `effective` `{tracker, scope, detected}`; `commit_template`, `require_issue_key`, `issue_key_pattern` (≤120 chars, compiles, a restricted grammar with a real backtracking bound — `devtools/key_pattern.py`: no back-references, no quantified groups, quantifiers ≤ {100}, two overlapping repeats separated by a required disjoint atom: 422 `field: issue_key_pattern`), `issue_key_required_in` ⊆ `branch | pr_title | commits`, read-only `issue_key_suggestion` `{pattern, required_in}`, and `agents_create_issues` (default `true`). 404 to a non-member. `GET /issue-tracker/?project_id=` → `{tracker: {name, noun, can_create, scope, scope_label, detected} | null, ask: {trackers: [{id, name, noun, scope_label, scopes: [{value, label, name}] | null}]} | null, required}` — `tracker` is the one in effect (stored, or detected from the workspace's connections); `ask` is set when Varic cannot tell. `POST /issue-tracker/?project_id=` `{tracker, scope}` (any member): stored only while the workspace has no admin-chosen tracker, else 409; 422 for a tracker not connected or a scope not listed. A tracker is only ever asked `get`, `create`, `create_child` or `comment` — never a search, never a status change. The integrations catalog carries `trackers` `[{id, name, preset, needs}]`. Template variables are `{type} {slug} {title} {id} {ticket} {date}`: `{ticket}` is the external issue key. `IssueFingerprint` is unique per `(workspace, tracker, fingerprint)` and claimed before the issue is filed.
- **GitHub in one place (R900–R903).** GitHub is connected once per workspace, in Integrations, by an admin or owner. New (`agentbuilder/api_workflow_code_hosts.py`): `GET /api/agent/workflow/code-hosts/?workspace_id=` → `[{host, label, connected, via: app|token|'', login, connected_by, state: valid|invalid|expired|unchecked|'', error, checked_at, repos: [{full_name, private, push, used_by: [project name], problem: ''|gone|install}], repos_error, can_manage, app_available}]`; `POST /code-hosts/{host}/token/` `{workspace_id?, token}` (admin; checked against the account, no repository needed; 400 when refused, saved `unchecked` when the host is unreachable); `POST /code-hosts/{host}/check/`; `DELETE /code-hosts/{host}/?workspace_id=` (admin) → `{projects}`, removes the connection from Varic only; `POST /code-hosts/{host}/repos/check/` `{workspace_id?, full_name}` → `{full_name, state: ok|refused|unchecked, error}`; `POST /code-hosts/github/use-grant/` `{workspace_id?, connect_id}` (admin) → `200` the host, or `409 {status: unset|pending|incomplete|revoked, detail}` until the round trip lands. A project's repository (`devtools/api/project_repository.py`): `GET`/`PUT /api/devtools/projects/{id}/repository/` `{host: 'github', full_name}` (owner; `409` when not connected or the repository refuses push, `404` when not in the listing, saved `unchecked` when unreachable) and `POST …/repository/check/` → `{host, full_name, state: ''|ok|refused|unchecked, error, checked_at, web_url}`. `ProjectCreate` and `ProjectOut` carry `repo_host` (default `github`); a project's repository is set only through `/repository/`. Creating, updating or deleting a code-host row through `/connections/` is admin-only. A workspace GitHub row stores no repository. The GitHub sign-in is `GET /github/oauth/start/`, `oauth/callback/` and `oauth/finish/`.
- **How a Slack agent answers.** An agent trigger's `config` carries `own_chats` (bool, `watch`: each new message is a chat of its own, answered in its thread) and `quiet` (bool, `match`/`watch`: its runs post nothing in the thread unless a person there mentions the bot); anything but a bool is 400. A turn carries `waiting` (running, paused on an unanswered approval), an agent `waiting` (how many of its running turns are), a chat `waiting`, and a `GET /agents/github-repos/` row `clones` (the agent gets a copy of the repo, not only GitHub's API).
- **Other apps' Slack posts start agents.** An `AgentEvent` of source `slack` made from another app's new top-level channel post has `payload.app` `{name, app_id, bot_id, user, heard_by}`, `payload.user` null, `payload.text` read from the message's text, blocks and attachments, and the key `app:<team>:<channel>:<ts>:`. It reaches `match`, `watch` and, when it names the bot, `mention`/`router` triggers, never the Slack workflow.
- **Create via AI (R869).** `POST /api/agents/draft/turn/` `{project_id?, workspace_id?, agent_id, model? ('' = the project default at its mid tier), messages: [{role: user|assistant, text ≤70000}] (1..40), form: {…the agent form's values}}` → `{text, raw, questions: [{id, text, multi, options: [{id, label, recommended, evidence}], kind?: repos|channel}] | null, draft | null, needs: [{kind: provider|github|slack|source|tracker, label, why}], connected: [str], problems: [str], model}`. `POST /api/agents/draft/needs/` `{project_id?, workspace_id?, agent_id, model?, form, needs}` (≤20 needs) → `{needs, connected}`: which of a reply's needs are still missing, with no model call; `connected` is one id per connection (`github`, `source:<id>`, `tracker:<name>`), compared to tell whether anything changed. Hosted nginx gives the turn route alone a 900s read. `draft` holds only values a save would accept (`name`, `summary`, `instructions`, `tools`, `repos`, `sources {ids, change}`, `network`, `sandbox`, `worktree`, `approvals`, `effort`, `model`, `provider` (with `model`, only when the form's own AI cannot run and the one answering can), `rules [{pattern, action}]`, `triggers [{kind, config}]`, kind ∈ schedule|webhook|mention|match|watch; a Slack trigger's `channel_id` is only ever one the person picked in the chat or one on the form's triggers, else absent; a trigger's `approvals` is dropped), `unblock [pattern]` (the agent's Block rules the person asked in the chat to remove; every other Block rule is kept ahead of the proposed `rules`, and one invalid rule leaves `rules` out whole); a setting left out keeps the form's value, and a refused one is named in `problems`. Nothing is saved. `POST /api/agents/{id}/take-back/` `{as_made: {…the agent as its create answered}}` → `{deleted}`: deletes a new agent only while nothing was done with it (settings as made; no memory, skill, chat, turn, trigger or route to it), judged under a lock on its row; `deleted: false` leaves it. 404 for an agent, project or workspace not the caller's; 400 with no AI chosen; 422 on a transcript out of bounds. The questions protocol carries `multi` (default false) per question, and a ```varic-answers `option` may be a list of option ids (parsed as `options`, `option` = the first). A draft question with `kind` is answered in a picker: `repos` (any of the connected repos; its 0..5 options are connected repos only; a question offering nothing but connected repos gets this kind too) with `{id, repos: ["owner/name", …]}`, of any length, and `channel` (no options) with `{id, channel: {id, name}}`, id `*` = any channel the bot is in. A draft option may be `recommended` with an empty `evidence`. AI Chat neither asks nor reads these.
- **Agents' issue tools, setup's naming hint.** Box surface: `WorkResultIn` carries **`naming_rule`** (default `{}`): on a SETUP result, the issue-key rule the repository's own files ask for (`setup_core.naming_rules`: commitlint `references-empty` with key `issuePrefixes`, a husky `commit-msg` hook, workflow steps that lint the PR title / branch / commits) as `{pattern, required_in}`; the server keeps it as `Workspace.issue_key_suggestion` only when it validates and the rule is off — never applied. Agent tools: Varic tool groups **`issues`** (`create_issue {title, body}`) and **`pull_requests`** (`open_pull_request {title, body, issue, repo, base}`), offered only to an agent with the new tool **`issues`** and only while the workspace can (a tracker that creates issues and `agents_create_issues`; a GitHub token for its repo). `open_pull_request` crosses `/host/work/{id}/agent/tools/` twice: `step: plan` → `{plan: {repo, branch}}` (no token: the worker pushes with its turn's `github_token`; `branch` is free in every project on the repo and on GitHub, `-2`, `-3`, … otherwise), the worker pushes the folder's HEAD to that branch (`host_agent/agent_pr.py`, never forced), then `step: open` (`branch` must be the plan's) opens the pull request (workspace branch / PR-title templates, `Implements <key>` in the body) and comments it on the issue once. A box whose `agent_version` is older than `agents_issues.ISSUES_SINCE` (1.0.15) is offered neither group. The comment on the issue is said once per `(workspace, key, pull request)` (`PullRequestComment`). Customer API: `GET /agents/{id}/issues/` → `{issues, pull_requests}`.

---

## The worker-box surface



**Status:** LIVE. A **worker box** is one machine that runs a workspace's work — many repositories, one identity, one install. Its object is `WorkerHost`.

**Its own secret space.** A box token authenticates only `/host/*` (and boxlink); no session, extension or install token opens it, and it opens nothing else.

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| H1 | `POST /api/devtools/host/observed/` | startup, then every 60s | `WorkerHostAuth` | `HostObservedIn` → `HostObservedOut` |
| H2 | `GET /api/devtools/host/assignments/` | every 60s | `WorkerHostAuth` | → `HostAssignmentsOut`, `Cache-Control: no-store` |
| — | `GET /api/devtools/workspaces/{id}/boxes/uninstall-command/` | by the app, once a box has been removed | session, any workspace member | → `{ uninstall_command }` (`curl -fsSL <PUBLIC_APP_URL>/box/uninstall.sh \| sudo sh`) · `403` not a member |
| H0 | `POST /api/devtools/host/enroll/` | once, by `install.sh` | none (the install token is the credential) | `BoxEnrollIn {install_token, hostname, os}` → `BoxEnrollOut {token, box_name, host_protocol}` · `409 {detail}` used / expired / unknown |

- **The box token is stored only as sha256** (migration `0128`). `WorkerHostAuth` looks it up by hash. A person never holds it: any workspace member copies a single-use install command (`vbx_…`, 24 h) whose token H0 spends for the box's long-lived `vbh_…`, returned exactly once. A re-enroll rotates it; the replaced token is accepted only on H4/H5 for a unit claimed before the rotation.

- `HostObservedIn`: `{ agent_version, container_runtime, runtime_version, isolation, disk_free_gb, workspace_root, last_error, host_protocol, public_ip, allow_digest }` (`host_protocol` is the highest the agent speaks; `public_ip` its `VARIC_PUBLIC_IP`; `allow_digest` its `VARIC_PRIVATE_ALLOW` fingerprint, `null` from an agent that predates it) — **host-owned columns and nothing else**. The schema cannot express `name`, `enabled`, `work_kinds` or `max_concurrent`, which is a stronger guarantee than a handler remembering not to read them.
- `HostObservedOut`: `{ name, enabled, work_kinds, max_concurrent, poll_interval_s, observed_interval_s, host_protocol }` — what the control plane decided, so a box that is disabled or granted no work kinds can say so in its own journal instead of polling into silence.
- `HostAssignmentsOut`: `{ host, enabled, work_kinds, projects: [{ project_id, name, github_repo, default_branch, work_kinds }] }`. **No secret rides this response**: a unit's credential is fetched out of band, per held unit (H6, H8, H9).
- **A box is one workspace's machine.** It serves the projects assigned to it (`Project.box`) and nothing else, minus an explicit `WorkerHostProject` row with `allowed=False`. The claim, `live_host_exists` and "is this unit yours" are all scoped by `project.box = host` (or, for a unit pinned to one box, `pinned_to = host`) and `workspace = host.workspace`; a box with no workspace claims nothing.
- **`HOST_PROTOCOL_VERSION = 2`** (`devtools/api/host.py`). Every field added since is additive with a default; a new kind is offered only to an agent that asks for it in `kinds` or `caps`.
- **`/api/devtools/workers/`** (the operator's box list and token mint, session auth, staff only; `devtools/api/host.py`) is served by the backend on both profiles.

### Claiming work (H3–H9)

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| H3 | `GET /api/devtools/host/next-work/?kinds=setup,rulebook_scan,agents,check,clone,purge&protocol=2&caps=projectless` | every 5s | `WorkerHostAuth` | → `204` idle · `200 NextWorkOut` (`project_id` null only for a box that sent `caps=projectless`) |
| H4 | `POST /api/devtools/host/work/{work_id}/progress/` | ≤10s while running | `WorkerHostAuth` | `WorkProgressIn` → `WorkProgressOut` · `409` stale |
| H5 | `POST /api/devtools/host/work/{work_id}/result/` | terminal, once | `WorkerHostAuth` | `WorkResultIn` (additive `commit`: the checkout a setup ran on) → `WorkResultOut` · `409` stale |
| H6 | `GET /api/devtools/host/work/{work_id}/credential/` | once per unit | `WorkerHostAuth` | → `HostCredentialOut`, `Cache-Control: no-store` · `409` not yours |
| H8 | `GET /api/devtools/host/work/{work_id}/agent/` | once per `agents` unit | `WorkerHostAuth` | → the turn spec `{turn_id, agent_id, project_id, session, prompt, fresh, background, history, agent, login, github_repo, default_branch, github_token, folder, varic_tools, memory, files}` (`login` may carry `base_url`, additive), `Cache-Control: no-store` · `409` not yours, not an agent turn, or no login |
| H9 | `GET /api/devtools/host/work/{work_id}/scan/` | once per `rulebook_scan` unit | `WorkerHostAuth` | → the scan spec `{project_id, agent: {model, provider, effort}, login, folder, github_repo, default_branch, github_token}`, `Cache-Control: no-store` · `409` not yours, or not a scan |

- `NextWorkOut`: `{ work_id, kind, project_id, project_name, github_repo, default_branch, ref, image, lease_seconds, host_protocol, note, approve, echo, digest, secrets, kept, script, autonomy, repo_image, prior_runtimes, repo_path, auth_mode }` — `default_branch` is the repository's own default as GitHub or the folder states it, or a branch a person chose; `''` when nobody could learn it, and the box then checks out the repository's own `HEAD`, never a guessed `main`. `note`…`prior_runtimes` are setup's (the person's words, a paused conversation's digest, names lifted out of `note`, Auto/Manual, the saved runtimes); `script` is a check unit's. **NO SECRET RIDES THE CLAIM** — it holds a per-deployment advisory lock, and a credential is served out of band. `204` is the ordinary answer on a 5-second poll, not an error.
- **Work with no project (`caps=projectless`).** An agent with no project (`Agent.project` NULL) queues its turns, background commands and job checks with `HostWork.project` NULL, `workspace` set, and PINNED to the box it runs on: its "Runs on" box (`Agent.box`), else the workspace's default box, else — on the desktop profile — "This computer" (`devtools/execution.py`, the one place box, folder and credential scope are decided). The server hands such a unit only to a box whose agent sent `caps=projectless` on H3: an older agent reads the project of everything it claims, and a unit it would mishandle is worse than one it never sees. `NextWorkOut.project_id` and `HostCredentialOut.project_id` are then `null` (`project_name`, `github_repo` and `default_branch` `''`), and H6 hands nothing for it: its login rides H8. Agent slots count per box across project and project-less units. A capability, not a protocol bump: `HOST_PROTOCOL_VERSION` does not move.
- **Agents and skills belong to the workspace (R565, R566, R567; `devtools.0164`, `agentbuilder.0021`).** `Agent.workspace` is set on every create (`POST /api/agents/` with `workspace_id`, else the active workspace; `project_id` optional), `Agent.project` is optional and SET_NULL, and an agent's name is unique within its workspace in any case (`UniqueConstraint(Lower(name), workspace)`; the upgrade renames later duplicates "<name> (2)"). "Runs on" (`box_id`) must be a box of the workspace and only an agent with no project has one; changing it re-pins that agent's QUEUED units, running ones finish where they are. `GET /api/agents/providers/` and `/models/` take `project_id`, else `workspace_id` + `box_id`. `DELETE /api/devtools/projects/{id}/` takes `?agents=delete|detach` and answers `409 {detail, agents: [{id, name}]}` when the project has agents and no choice was given. `agentbuilder.Skill.workspace` is set, `project` optional (SET_NULL); `GET/POST /api/agent/workflow/skills/` take `workspace_id` or `project_id` (its workspace) or neither (the active one), and the default skills are seeded once per workspace.
- **H8 `login` under the LLM proxy.** With `VARIC_BOX_LLM_PROXY` on, a server box is never handed a vendor key or a model server's token: `login.key` is a job token (`vjt_…`, revoked with the unit) and `login.base_url` Varic's `/llm/<vendor>` URL; for `endpoint`, `login.endpoint` is `{base_url: …/llm/endpoint, token: vjt_…}`. The box applies `base_url` to its CLI (`agents_core.login.from_key`). "This computer" is unchanged: its login is direct. A send to a team agent whose workspace has no box at all is `409` "This workspace has no box to run agents yet — add one in Boxes."; a trigger's turn fails with that sentence.
- **H8 `folder` — where an agent turn works.** With a project: on "This computer", the project's own folder (`folder` = its path); on a server box, `folder` is `''` and the box works in a clone of the project's repo it keeps per agent (`<workspace_root>/<project_id>/agents/<agent_id>`, from `github_repo` / `github_token`). With no project: `folder` is `''`, `project_id` null, no repo or GitHub token, and the box works in a scratch folder of the agent's own, `<workspace_root>/agents/<agent_id>/work`, made on first use beside its chats and memory (`host_agent/agent_unit._workdir`). The login is the work's credential scope under D3: the project's, else its workspace's; the workspace's alone with no project.
- **`clone` / `purge` units (a project moving boxes, `devtools/box_move.py`) are PINNED** to one box (`HostWork.pinned_to`) — with work that has no project, the only units that do not follow `project.box` at claim time. Every box may claim them whatever its `work_kinds`, and no model key is required. A `clone` result carries `detail.head` (the commit now in `<workspace_root>/projects/<id>/ref`); without it the clone failed. Additive: an agent that never sends `clone,purge` in `kinds` is never handed one, so `HOST_PROTOCOL_VERSION` does not move.
- **The claim runs under advisory lock `5_000_001`.** Inside the lock: refuse if the box is disabled, refuse a kind it does not accept, refuse below the disk floor, **count in-flight units against `WorkerHost.max_concurrent`** (agent turns are outside it, with their own `AGENT_SLOTS = 4`), then `SELECT … FOR UPDATE SKIP LOCKED` the oldest queued unit across the projects it may serve. Ships at 1 and is tested at 1 **and** 2, so N>1 is a config change rather than a re-derivation of in-flight accounting inside the lock.
- **D3 — the model credential comes from the PROJECT, else its WORKSPACE, and never from anywhere else.** One resolver (`devtools/credresolve`: `anthropic_key_for`, `subscription_token_for`, `model_keys`, `model_key`, `chatgpt_auth_for`) answers every key read, per provider: the project's own key, else the key saved for its workspace (`WorkspaceCredential`, and for Anthropic a `Connection` with `project` NULL), else nothing. **Never a key from the server's own environment:** `config/settings_common.VENDOR_KEY_ENV` (`ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, the Gemini/Google keys, …) are dropped from the process at startup. **On the desktop profile** (a personal workspace) the rungs are the same two: the project, then the personal workspace — nothing of a team workspace's is ever spent there. The Claude subscription and the ChatGPT sign-in are "just me" only: hosted stores neither (`MODEL_ACCESS_SUBSCRIPTION_STORE`, `PERSONAL_LOGINS_STORE` off — a ChatGPT sign-in at workspace or project scope is a `400`), and a team server's project create needs a `github_repo` (`422`); a folder project is a personal workspace's. Nothing means the unit STAYS QUEUED with `error_kind='no_credential'` and a sentence naming what is missing; the claim moves on to the next candidate, and adding the key — to the project or to the workspace — is all it takes to start it. varic never spends ANOTHER project's key, not even a sibling's in the same workspace, and never another workspace's. Work with no project resolves the workspace's keys alone. This holds for every kind alike — setup, scans, chat and agent turns (H8). An unpinned project infers its VENDOR from its own keys while it spends its own and holds any, and from the workspace's only on workspace AI or when it holds none: a workspace key never flips its vendor. Any active member of the workspace manages its keys (`/api/devtools/workspaces/{id}/ai-keys/`); a project's own keys (`/projects/{id}/credentials/`) are its override. A project set to its workspace's AI (`Project.ai_source = 'workspace'`, Settings › AI) skips its own rung for every MODEL credential — keys, subscription, ChatGPT sign-in, model server — and keeps its GitHub identity; never chosen, it reads as `own` when it holds a key. The model server a unit dials resolves on the same two rungs (`credresolve.server_for`): the project's own, else the workspace's (`/api/devtools/workspaces/{id}/endpoint/`, any member). H6 therefore never answers `200` with an empty key, and it derives the project from the WORK ROW rather than from a parameter — holding a box token is not a licence to read every project's secrets one id at a time.
- **Chat belongs to the workspace and is PRIVATE to its author until shared (R560, migration `devtools.0162`).** `DevToolsConversation.workspace` is required, `project` optional (NULL = the workspace AI Chat), `owner` is the author and `visibility` is `private` | `shared`. Any active member of the workspace may READ a shared chat and COPY it (`POST /api/devtools/workspaces/{id}/conversations/{cid}/copy/` → a new private chat of the copier's, same project, messages copied); only the author posts to it, renames, pins, deletes, shares or unshares it — anyone else gets `403` on a shared chat and `404` on a private one, whose existence is not theirs to learn. A project's chats keep their routes (`/api/devtools/conversations/?project_id=`, `/chat/stream/?project_id=`); a chat with no project uses `/api/devtools/workspaces/{id}/conversations/` (list, `{cid}/messages/`, `{cid}/`, `{cid}/toggle-pin/`) and `/api/devtools/workspaces/{id}/chat/stream/` + `/chat/stop/`, and spends the workspace's keys under D3 with no repo, box or code tools; `share/` and `unshare/` live on the same workspace path for every chat. Deleting a project deletes its chats.
- **Integrations connect once per workspace (R562).** A connection (`agentbuilder.Connection`: Slack, GitHub, MCP sources, databases) made anywhere is the workspace's own row (`project` NULL, `workspace` set) — `POST /api/agent/workflow/connections/` with `workspace_id`, else the project's workspace, else the active one — and every project in it, and every project-less agent and chat, uses it. `GET /connections/?workspace_id=` lists the workspace's rows; `?project_id=` lists the workspace's plus any row the project still holds of its own, which acts ahead of the workspace's for the same integration, for that project only (`devtools/connection_scope.py`: `visible`, `first`). Never a sibling project's row, never another workspace's. Any active member changes or removes a workspace row; a project's own row stays its owner's. Add to Slack starts with `?workspace_id=` (`/slack/oauth/start/`), the agent forms read `GET /api/agents/slack/?workspace_id=`, and the catalog is also served at `/api/devtools/workspaces/{id}/integrations/catalog/`. A workspace's Slack fires a project's Slack workflow only when exactly one project in the workspace uses it; its agents answer in every case. GitHub is the workspace's code-host connection (`/code-hosts/`, admin-managed); a project picks its repository with `PUT /projects/{id}/repository/`, and the workspace row binds no repository. **That row is also a read-only CHAT source** (`devtools/chat_sources.py` `github_for`; tools in `agentbuilder/integrations/github_chat.py`): a chat turn in the scope — a project's or the workspace's — is offered it behind the same `sources` / `source_tools` / `source_call` catalog as a dialled source, ticked by its connection id in the send's `sources` like every other row, and reported in the done frame's `sources` (`used`, `calls`, `unreached`) in the existing shape; no payload changes. Eight fixed GETs (repositories, directory, file, README, code search, commits, open pull requests, open issues), never a model-supplied URL. Chat only: a workflow step's resolver (`agentbuilder/agent_sources.py`) never offers it.
- **"This computer" (the desktop profile's box, `WorkerHost.this_computer`) speaks H1 and H3–H6 as a box and is never a server.** Its token is minted only by `POST /api/devtools/host/local-box/` (header `X-Varic-Host-Token`, the app's own token; the route exists only where that setting does; body `{live: [box_id]}`, the boxes whose agent the app has running) → `[{box_id, token}]`, after making a "This computer" box for every workspace that has none (so an agent with no project can run here before any local project exists): a NEW token per call for every box not in `live`, the old one dead at once (no `previous_token_hash`), `work_kinds=['setup', 'agents']` (an agent turn runs in the project's folder, or with no project in its scratch folder: H8's `folder`), and every unit the last agent held ended as lost. A box in `live` gets no row and keeps its token and its work. Additive, to this box ONLY (a server box is sent the defaults): `NextWorkOut.repo_path` and `.auth_mode`; `HostCredentialOut.repo_path`, `.auth_mode` (`'subscription'` | `'api_key'`) and `.oauth_token`. The credential is the project's own, direct (no LLM proxy between two processes on one machine, no GitHub token): `oauth_token` set and `anthropic_key` `''` for `'subscription'`, the reverse for `'api_key'`. **No secret rides the claim** here either: `oauth_token` is on H6 only. D3 follows the choice: a subscription project with no token stored stays queued by name. Its model credential follows D3: the project, then its workspace. A check-in from this box never cuts the workspace over, it is never the default box, never claims `clone`/`purge`, and is in no box list. `HOST_PROTOCOL_VERSION` does not move.
- **A rulebook scan is an ENQUEUED unit** (`devtools/rulebook_scan.py`): a Rescan, a project create and a credential write each queue one `rulebook_scan` unit per project, never two. A worker claims it like setup, reads its spec from H9, runs ONE read-only model turn in the project's reference clone (a box) or the folder ("This computer"), and answers on H5 with `detail.system_md` and `commit`. A unit whose project has no model selected, no model access or no GitHub access stays `queued` and says which in the rulebook status. One scan runs per worker at a time, outside `max_concurrent`.
- **H4 is the only heartbeat.** Every progress post extends the lease; two endpoints where one does the job is two contract surfaces and two ways to disagree about liveness. `seq` is monotonic per `work_id` and the server drops `seq <= frame_seq`, so a retry after a blip is idempotent. Frames append to a bounded tail on the row; the full log rides the result. `WorkProgressOut` carries `{cancel, lease_seconds, inbox, recorded}` — `cancel` is the Stop button's channel: a setup box turns it into the agent's cancel Event (refused shell calls from the next command boundary), an agent turn stops. A setup unit's frames are the agent's events and the server numbers each one `i` as it lands; `WorkResultIn` carries `frame: dict = {}` (the laptop's terminal frame, `setup_core.frames.done_frame`) and accepts `error_kind='stopped'` for a run a person stopped before it verified. `/setup/status/` on cloud reports `can_stop: true`, `sandboxed: true` and `asks` (the last run's open questions, until a press claims the slot); `/setup/capture/` accepts the laptop's `stop`/`replace`/`approve`/`note` plus `follow`/`work_id`/`since`/`started` (the watch's hand-over). A setup result post is retried through a transport failure or a 5xx for up to 9 minutes (under the lease); a 4xx is an answer and is not retried. `POST /workspaces/{id}/boxes/{box_id}/install-command/` returns the box's LIVE unused command unless `?fresh=true` ("Get a new command"), which replaces it; enrolling a replaced command answers 409 with "replaced by a newer one".
- **A write to a unit this box no longer holds is `409`, never `404`.** The unit usually exists and has moved on — reclaimed by the sweeper, already answered, or never this box's — and a box that lost its lease and came back must not overwrite the answer that replaced it.
- **The lease is READ.** `devtools.tasks.reclaim_stale_work` (every 60s, `provisioning` queue, beat row created by migration `0126`) ends an expired `running` unit through its kind's `on_lost` (`devtools/host_work_kinds.py`: setup fails `host_lost`; a `rulebook_scan` unit is queued again, up to 5 attempts, then the rulebook reads `failed`), and NAMES a `queued` unit that no live box can serve (`no_host`) without failing it — a box coming online tomorrow should still pick it up.

### `/llm/` — the model proxy a box job calls

- **`/llm/` (boxlink)** takes a job token (`vjt_…`, `llm_tokens`), rate-limited per project (per workspace with no project) and holding at most 4 open streams. Vendors (`boxlink/llm_routes.py`): `anthropic` (`v1/messages[/count_tokens]`), `openai` (`v1/responses`, `v1/chat/completions`), `google` (`[v1beta/]models/<m>:generateContent|streamGenerateContent|countTokens`, key in `x-goog-api-key`, any `key=` dropped), `openrouter` (`v1/chat/completions`) and `endpoint` — the project's or workspace's model server, behind the same address guard as chat (`v1/messages`, `v1/chat/completions`). Base URLs: `<PUBLIC_APP_URL>/llm/` + `anthropic`, `openai/v1`, `google`, `openrouter/v1`, `endpoint`. Bodies are never logged or stored; each call leaves one `LlmProxyUsage` row naming the project and workspace.

---

### Model — one per project and per workspace

A project stores one model (`Project.model`) and a workspace one (`Workspace.model`): every
picker opens on it — the project's, else its workspace's; with no project, the workspace's — and
any other model may be picked anywhere (`devtools/ai_model.py`). Varic's own background calls,
the rulebook scan and setup take their models from its provider, hidden. A first connect sets
it where none is set (`devtools/first_model.py`).

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| M1 | `GET /api/devtools/models/` | every model picker | session | `?project_id` \| `?workspace_id` → `ModelListOut {models, chat_runtimes, chat_effort_runtimes, agent_runtimes, model, chat_default_model, ai_chosen, key_sources}`; always `200` |
| M2 | `PATCH /api/devtools/projects/{project_id}/` | Settings › AI, Model | session, owner | `{model}` — a catalog id, `endpoint/<name>` or `<provider>/<id>`; `''` clears it → `ProjectOut {…, model}` · `400` "Unknown model: …" |
| M3 | `PATCH /api/devtools/workspaces/{id}/` | Workspace settings › Model | session, active member (a rename: an admin) | `{model}`, as M2 → `WorkspaceOut {…, model}` |

### Providers — the one registry

Every AI provider the app offers, and how each one connects, is one entry in
`services/backend/devtools/providers.py` (`REGISTRY`); the app's copy is generated from it
(`infra/scripts/gen_providers.py` → `apps/frontend/src/providers/registry_gen.ts`, drift fails
`--check`). A personal plan (Claude subscription, ChatGPT sign-in) is offered only "just me, on
this computer" and on a project that runs here; `hidden` keeps a provider off every screen while
its plumbing stays.

`live_models` marks a gateway (OpenRouter): its models are typed and looked up live at that
fixed, public address and never listed in the catalog. P2 and P3 exist for such a provider alone
(`404` for any other), and nothing keys on a provider's name.

`decides.rank` orders the Decisions APIs Automatic tries (`providers.deciders`, served on the
project as `decision_options`): a vendor's own first, a gateway last (`providers.LAST`).

`GET /api/devtools/models/` tells each picker which runtimes its surface runs on this server:
`chat_runtimes` (AI Chat) and `agent_runtimes` (a workflow agent step). Each is a list of catalog
runtimes plus, by its own id, every gateway (always served -- there is no switch). Both are
read off the gate that refuses the work, so the picker and the route cannot disagree.

| # | Method + path | Called | Auth | Request → Response |
|---|---|---|---|---|
| P1 | `GET /api/devtools/providers/` | every connect surface | session; `?project_id` a project's reader, `?workspace_id` an active member | `?project_id` \| `?workspace_id` \| `?local=true\|false` (a project not yet created) → `{scope: 'team'\|'just_me'\|'project'\|'', providers: [{id, label, methods, connected?, key?}]}` — visible providers only. `key` (a project or a workspace scope, a provider an API key connects): `{whose: 'team'\|'mine'\|'project'\|null, tail, refused}` — the key work there WOULD spend by D3's order, never the key. `mine` is a personal workspace's own (the desktop's backend), `team` a team workspace's; `tail` is `sk-or-…abcd`, `null` with no key and for a sign-in; `refused` is the vendor's last Check now of that stored key answering no |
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
| V1 | `GET /api/version/` (also `HEAD`, `OPTIONS`) | the desktop app (title-bar server chip, the connect check, its update/block decision), the Chrome extension, web Settings → Account "Server version", the ops console header | none — anonymous, before sign-in | `200 {version: "1.5.2", min_app_version: "1.5.0", api_contract: null, shell_contract: 24, extension_contract: 1}`, `Cache-Control: public, max-age=60`, never a `Set-Cookie` (`config.middleware.Cookieless`) · `503 {detail: "Version unavailable"}`, `Cache-Control: no-store`, while `VERSION` is missing or malformed (the `core.E001` system check fails the boot too) |

- `version`: the release, semver (`x.y.z`, optional `-pre`). `min_app_version` = `<major>.<minor>.0`
  of it: an app older is refused by the app itself, as is an app newer than `version`.
- `shell_contract`: `SHELL_CONTRACT_VERSION` below, held equal by `test_contract_surface.py`.
  `extension_contract`: `core.release.EXTENSION_CONTRACT`, the Chrome extension API this server
  serves; the extension refuses a server older than its own. `api_contract`: always `null`
  (nothing versions the customer API apart from the release).
- Adding a field is additive; removing or renaming one breaks every installed app.
- A workspace's box rows (`GET /api/devtools/workspaces/{id}/boxes/` and every response embedding
  one) carry `agent_version`, `server_version` and `version_state` (`match` | `differs` |
  `incompatible` | `unknown`, `core.release.skew`), additive. The ops console's `GET /ops/boxes`
  carries `version_state` per box and `server_version` + `versions_differ` on the fleet.

## Versioning policy

| Counter | Constant | Versions | Bumped when |
|---|---|---|---|
| **Box protocol** | `devtools/api/host.py:HOST_PROTOCOL_VERSION` (**2**) | the worker-box surface (H0–H9) | a change an agent must understand to stay correct; additive fields and new kinds offered by `kinds`/`caps` do not bump it |
| **Shell** | `apps/desktop/main.js:SHELL_CONTRACT_VERSION` + `infra/scripts/release-ui.mjs:CONTRACT_VERSION` + `services/backend/core/release.py:SHELL_CONTRACT_VERSION` (**24**) | what the desktop shell can load; it is the **OTA version ceiling** | a shell release whose UI an older shell must not load — OTA refuses a UI bundle whose `contract_version` is above the shell's |
| **Extension** | `services/backend/core/release.py:EXTENSION_CONTRACT` (**1**) | the Chrome extension API | a change an older extension must not call |

- **The shell pair IS a lockstep:** `apps/desktop/main.js` and `infra/scripts/release-ui.mjs` must carry the same number, or a signed UI bundle is refused at install by shells that are current. Asserted by `infra/scripts/tests/test_contract_surface.py::TheShellPairAgrees` and checked again by `infra/scripts/release.sh`.
- **A field that is unsafe to IGNORE is breaking, even when it is additive and defaulted.** The usual additive-is-free rule assumes a client that drops an unknown field still behaves correctly. Prefer a capability handshake (`caps=` on H3) to the integer whenever "ignored" is worse than "refused": the server withholds such work from a client that has not advertised it.
- Every number is independent of the backend's database schema (Django migrations). Do not couple them.

---

## The implementation

One: the Django backend (`backend/devtools/api/`). When this doc and the code disagree, the code is authoritative and this doc is the bug. It runs on two profiles and serves this surface on both:

1. **Hosted** — `config.settings`, Postgres, celery.
2. **Desktop** — `config.settings_desktop`, one SQLite file, on `127.0.0.1` inside the desktop app.

## Conformance

Two checks, both against the one implementation:

1. **The contract surface, static.** `infra/scripts/check_api_parity.py` check B reads every `` `METHOD /api/...` `` row in the tables above and requires a backend route decorator for that path **on that method**. `infra/scripts/tests/test_contract_surface.py` runs it, pins the rows the table is known to hold (so a table that stops parsing is red, not empty), and asserts the shell pair agrees. Both run in `infra/scripts/preflight.sh`. What it cannot see: request bodies, response shapes, status codes, auth.
2. **The real worker, end to end.** `infra/scripts/e2e_desktop_backend.py` boots the backend on its desktop profile the way the app does and runs the app's real box agent against it with a stub `claude`: a rulebook scan of a folder, chat, setup and workflow steps, then a clean quit. In preflight.

**Profile differences on this surface:**

- **A `rulebook_scan` unit of a LOCAL project** is claimed only by the "This computer" worker of the machine that holds its folder (`local_box.runs_here`); that worker scans the folder without fetching or switching branch, and answers `commit` as HEAD — `<sha>-dirty` when the folder holds uncommitted work.
- **`HostCredentialOut.oauth_token`** is served only to "This computer", and only where `MODEL_ACCESS_SUBSCRIPTION_STORE` is on (off on hosted, on in the desktop profile).

**Treat any new call a box, the desktop shell or the extension makes as a contract change** that the backend and this document absorb together.
