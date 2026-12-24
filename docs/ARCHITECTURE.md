---
status: live
summary: How varic is put together — one backend on two profiles (hosted and desktop), one frontend, worker boxes that run the work, what lives where, how the contract is kept honest, and the structural debt a newcomer will hit.
---

# Architecture

Read this before your first change. It explains the one design decision everything else
follows from, and it is honest about where the codebase does not yet match its own ideas.

Companion documents: [CONTRACT.md](CONTRACT.md) is the authoritative HTTP surface clients in
the field depend on (worker boxes, the desktop shell, the version check);
[CONTRIBUTING.md](CONTRIBUTING.md) is how to actually land a change; `CODEBASE_RULEBOOK.md` at
the repo root is the convention checklist.

---

## 1. What the product is

Varic is a shared AI workspace for a team. A **workspace** holds **projects** (each a git
repository), **AI Chat**, **Workstreams** (a branch built by chatting with one builder agent,
then shipped as a pull request), **Agents** (configurable AI teammates that answer in chat,
Slack, on a schedule or from a webhook, and act through tools), and a **Workflow** builder
for multi-step pipelines in which an agent is one node. Around them sit the **rulebook** (each
project's conventions, one file every coding turn reads), **Knowledge** (product intent the maintainers
write), **setup** (how to run a project, worked out by an agent), credentials and integrations
(GitHub, Jira, Linear, Slack, MCP sources).

It ships two ways: a hosted server (a **team** workspace), and a desktop app that runs the same
backend on the user's own machine (a **personal** workspace, "This computer").

## 2. The keystone: one backend, two profiles, work on boxes

This is the decision the repository is shaped around.

```
                    ┌──────────────────────────┐
                    │   apps/frontend (React)  │   ONE UI, compiled once
                    └────────────┬─────────────┘
                                 │ /api
                    ┌────────────▼─────────────┐
                    │   services/backend       │   ONE backend (Django + ninja)
                    │                          │
                    │   hosted profile         │   Postgres, Redis, celery
                    │   desktop profile        │   one SQLite file, threads,
                    │                          │   inside the desktop app
                    └────────────┬─────────────┘
                                 │  CONTRACT.md — the box surface (H0–H9, /llm/)
                    ┌────────────▼─────────────┐
                    │   services/host_agent    │   ONE box agent: setup, rulebook
                    │   (+ agents_core)        │   scans, agent turns, checks
                    └──────────────────────────┘
```

The desktop app starts the same Django code on its **desktop profile**
(`config.settings_desktop`): one SQLite file, no Postgres, Redis, celery or Docker. Background
work runs on threads (`core/background.py`) with a scheduler thread (`core/scheduler.py`), and
a project's folder is read in-process through `host_agent`
(`devtools/box_transport/inproc.py`).

**Work runs on a box.** Setup, rulebook scans, agent turns and job checks are `HostWork` units a
**worker box** claims over outbound HTTPS (`services/host_agent`, the H3–H5 loop in
CONTRACT.md). On a hosted server the box is a machine the workspace enrolls
(`install_host_agent.sh`); on the desktop it is "This computer", a box agent the app starts
beside its backend (`apps/desktop/lib/backend/children.js`). The same agent code runs in both;
only the box's identity differs. A box never holds a model key on a server: it gets a job token
for the LLM relay (`services/backend/boxlink`). Server and box setup:
`docs/RUNNER_SETUP.md`.

**Workspace kind.** Where work runs is a fact of the workspace, derived from which backend
serves it (`local_box.plane()`), never stored per project: a **personal** workspace lives on
the desktop profile (this computer, no account), a **team** workspace on a hosted server. The
desktop app lists both; a team workspace opens as the hosted server's own web UI in a view
inside the same window (`apps/desktop/lib/cloudview.js`). Nothing crosses between the two.

## 3. The map

| Path | What it is |
|---|---|
| `apps/frontend` | The React SPA. One build, served on both backend profiles. Chakra v3 via `@varic/ui`. |
| `apps/control-panel` | Ops console (control.varic.ai): boxes and the host-work queue. Separate, smaller React app. |
| `apps/desktop` | Electron shell. Plain JS. Spawns the backend (desktop profile) and one box agent per personal workspace as child processes, and bundles a Python runtime and the agent CLIs. |
| `apps/extension` | The Chrome extension. |
| `apps/docs` | The public documentation site. VitePress, static build. Standalone package, not a workspace member. |
| `services/backend` | Django + django-ninja. The one backend, on two profiles: **hosted** (Postgres, Redis, celery) and **desktop** (`config.settings_desktop`, started with `python -m proc_core.tether gunicorn -c config/gunicorn_desktop.py config.wsgi`): the same code on one SQLite file with no Redis, celery worker or Docker, background work on threads. Apps: `devtools` (the big one — its HTTP surface is `api/`, one module per bounded context, plus `box_transport/ cage/ code_hosts/ credresolve/ extension/ harness/ models/ prompts/ schemas/ tasks/`), `agentbuilder` (workflows and integrations), `opsconsole`, `core`; `boxlink` is the box channel and LLM relay, a separate ASGI service in the same image. |
| `services/host_agent` | The box agent: a standalone wheel that claims work, runs setup, rulebook scans, agent turns and checks, and reports. Installed on a server by `infra/scripts/install_host_agent.sh`; started by the desktop app for "This computer". |
| `services/agents_core` | The agent runtime: harnesses, sandbox, model proxy, rules gate, turn loop. Shared by the box agent and the backend. |
| `services/setup_engine` | The setup engine (cage, throwaway setup box, runtime store), one engine for the laptop and the box. |
| `services/renderer` | The render sidecar: Chromium for the hosted profile's chat PDFs, in its own image and a container with no network, reached over a unix socket (`devtools/browser_renderer.py`). Stdlib + playwright; no Django, no secrets. The API image carries no browser. |
| `services/llm_core` | **The one model layer, shared by the backend, the box agent and `agents_core`.** Organised by SEAM, not by layer: `providers/` is the HTTP vendor axis (one file each behind `base.py` and a `registry.py`), `harnesses/` is the CLI/SDK agent axis (claude · codex), and `prompts/ tools/ refscope/ catalog/ runtime/ sources/ web/` are the rest. Call sites import capabilities from the package (`from llm_core import agent_sdk`), never a location. |
| `services/{knowledge,plans,resolver,setup,credentials,proc}_core`, `services/integrations` | Small shared packages. `proc_core` holds `tether` (a child dies with its parent) and `proctree` (a process's descendants end with it). |
| `packages/ui` | `@varic/ui` — the design system. App code must never import `@chakra-ui/react` directly (ESLint hard-fails). |
| `packages/shared` | Shared types + ops API client. |
| `infra/scripts` | Gates and ops tooling — `preflight.sh`, `test_gate.py`, `release.sh`, `check_api_parity.py`, `gate_audit.py`, the box installer and bundle. |
| `docs/` | Everything written down. The repo root keeps only `CLAUDE.md` and `README.md`. |

**How to extend it** is a separate page, and the shortest useful summary of the tree:
[EXTENDING.md](EXTENDING.md) maps a goal to the one place it belongs. The rule underneath
it is that this repo is organised by **seam** — a capability with three roles: a
definition, a provider, and a consumer that reaches the provider only through the
definition. One role alone is not a seam. Its corollary is worth stating twice: **nobody
branches on an id.** `if provider == 'openai'` outside `providers/openai.py` is the
dispatch table growing back, and there is an AST test that says so.

Every vendor in `llm_core.providers.registry.HTTP_VENDORS` (all but Anthropic) serves every
surface, on every plane. There is no switch.

**Import roots.** `services/` is the Python import root — `llm_core`, `agents_core`,
`host_agent` and the `*_core` packages are imported as top-level names, and Django is invoked
from `services/backend/` so its apps are `devtools.x`, not `backend.devtools.x`. This is
convention, not packaging: it works because the cwd or `PYTHONPATH` is set correctly, which
is why scripts under `infra/` insert paths by hand. The box bundle ships the import closure
(`infra/scripts/box_code_paths.sh`), and `box_bundle_smoke.sh` proves it imports on a clean
machine.

## 4. Data and state

- **Hosted profile:** Postgres (`db`), Redis (`redis`), celery workers (`celery`,
  `celery-beat`, and on prod `celery-checks` for Test server's `checks` queue), `boxlink`,
  `slack-socket`, `renderer`, `searxng`. Brought up with `docker compose up`.
- **Desktop profile:** one SQLite file, `<userData>-backend/varic.sqlite3` (WAL, every
  transaction `BEGIN IMMEDIATE`), job logs and attachments beside it; no Redis, no celery.
  One server per data folder. `manage.py desktop_migrate` runs before the server starts: it
  refuses data a newer app has used and copies a database it is about to migrate.
- **A box:** keeps the projects' code (a reference clone per project, setup's mirror and
  worktrees, each agent's folder and chats) under its workspace root, and reports everything
  else back over the contract. Nothing on the server clones a customer repository.

## 5. How the contract is kept honest

There is one backend, so there is nothing to mirror. What can still drift is a client that
ships on its own schedule — a worker box, the desktop shell, the extension:

1. **`docs/CONTRACT.md`** — the frozen box surface (H0–H9, `/llm/`), the customer API rows,
   and the version check (V1), with their counters (`HOST_PROTOCOL_VERSION`, the desktop shell
   pair, the extension contract). Prose, but authoritative.
2. **`infra/scripts/check_api_parity.py`** — static, in preflight. (A) every path the
   frontend calls is a route the backend declares; (B) every endpoint row in
   `docs/CONTRACT.md` is a backend route on that method. Catches the button that 404s and the
   endpoint a deployed box still calls — both invisible to lint, typecheck and build.
3. **`infra/scripts/e2e_desktop_backend.py`** — boots the desktop profile the way the app
   does and runs the app's real box agent against it: a rulebook scan, chat, setup and
   workflow steps, then a clean quit.
4. **Shared code.** `llm_core`, `agents_core`, `knowledge_core`, `plans_core` and the other
   `*_core` packages are imported by the backend and the box agent. Reach for extraction
   before a second copy.

## 6. Where the gates are

| Gate | Runs | Covers |
|---|---|---|
| `ruff check` / `ruff format --check` | pre-commit + CI (`python`, ~15s) | All Python. Config and reasoning in `[tool.ruff]` in the root `pyproject.toml`. |
| `eslint` | pre-commit + CI (`frontend`) | Design-system bans only, deliberately. |
| `check_file_size.py` | pre-commit + CI (`python`, ~1s) | 500-line ceiling — a new file over it fails; the files already over are baselined at their size and may only shrink. Covers TS and Python (ruff has no file-length rule). |
| `tsc --noEmit` | CI (`frontend`) | All four TS projects, `strict`. |
| `infra/scripts/test_gate.py` | CI (`tests`, PRs) | **Discovers** every hermetic suite plus the Django apps. Green is held by `infra/scripts/known_failures.txt`, which may only shrink. |
| `infra/scripts/preflight.sh` | CI (`preflight`, PRs with the `ready` label) | Real-stack golden journeys: boots the backend (desktop profile) and its box agent against a fixture repo, drives headless Chromium (`infra/scripts/journeys/`), asserts which branch moved. |
| `infra/scripts/gate_audit.py` | inside preflight | The requirement registry — every blessed requirement in `docs/requirements/` has a live test that a gate really runs. |

The distinction that matters: **`test_gate.py` discovers, `preflight.sh` enumerates.** That
is not an inconsistency. Golden journeys cannot be discovered — they need a booted stack —
so they are named by hand. Unit suites can be, so they are.

## 7. Known structural debt

A new engineer will hit these in week one. They are written down so nobody has to
rediscover them, and none of them is a secret.

- **Two files are over the 500-line ceiling:** `llm_core/harnesses/claude/agent_sdk.py` and
  `infra/scripts/gate_audit.py`. They are grandfathered in
  `infra/scripts/file_size_baseline.txt` and **may only shrink**. Everything else is under the
  ceiling, and a new file over it fails.
- **`devtools` is a god-app.** Its models are one-per-module under `devtools/models/` and its
  HTTP surface is one module per bounded context under `api/`, but it still mixes auth,
  workspaces, projects, chat, agents and boxes with **no service layer**, and `agentbuilder`
  imports it heavily, much of that into `devtools.models`. That cycle is the real blocker to
  reasoning about either app alone. `agentbuilder`'s `integrations/` is the pattern to copy — a
  manifest, a registry, and a contributor story written down.
- **One file exists in two copies.** `model_catalog_gen.py` is byte-identical in
  `services/backend/devtools` and `services/llm_core/catalog`. It is generated
  (`infra/scripts/gen_model_catalog.py`) and drift-checked, so it is managed.
- **The frontend has no component tests.** Browser coverage comes from preflight's Chromium
  journeys only.
- **`requires-python` says `>=3.10` and is wrong for the backend.** CI, every Dockerfile and
  the bundled desktop runtime are all 3.12, and ruff targets `py312`. The box agent's 3.10 floor
  (`services/host_agent/pyproject.toml`) is measured and right.

## 8. Deployment

- **Releases** run in GitHub Actions, in two lanes: `/uat-deploy` dispatches
  `.github/workflows/release.yml` (`lane=uat`), which gates main, names the build
  (`x.y.z-uat.N`, nothing committed), builds its server images, pins them at get.varic.ai
  (staged), deploys uat and publishes the uat app. A version is released by one merged release
  PR, the last commit of that version; uat builds that commit, its `v<x.y.z>` tag builds the
  release images (`server-images.yml`), and `/full-deploy` (`lane=production`) promotes that
  build — the release images, the app built from the build's tag — to production, then moves
  get.varic.ai's `latest`. From any machine, with each lane's
  secrets in the GitHub environment named like it.
- **Web** — the release's GHCR images, pinned by digest at get.varic.ai and run by the box's own
  `varic update --version <v>` (the self-host path, R684), reached through the root wrapper
  `infra/deploy/varic-deploy`; `uat.varic.ai` is the live
  environment. `varic.ai` is the marketing site: the website's own repository owns its content and its nginx rules and ships both; `infra/nginx/varic/` keeps only the shell of the block (certificate, update feed, box channel, `/download`). Ops console at `control.varic.ai`.
- **Worker boxes** — the web image carries the box bundle (`varic-host.tar.gz`, built by
  `infra/scripts/box_bundle.sh`) and serves `/box/install.sh`; a box is installed or upgraded
  with `install_host_agent.sh install|upgrade` from that bundle.
- **Desktop** — electron-builder produces a signed `.dmg` (macOS arm64 + x64), an NSIS installer
  (Windows x64) and an AppImage (Linux x64 + arm64), built by
  `.github/workflows/desktop-release.yml` (called by `release.yml`) and published by
  `infra/scripts/release.sh`; OTA updates are published under
  `app.varic.ai/desktop` (production; `varic.ai/desktop` serves the same files for older
  installs) and `uat.varic.ai/desktop` (uat builds, `x.y.z-uat.N`). **Two channels with different apply semantics, and confusing them
  wastes a test cycle:** the *UI* channel is same-session — a new bundle lands in the cache,
  the renderer shows a Reload banner, and `location.reload()` serves it without a relaunch
  (the backend re-reads the active-bundle pointer per request, `core/desktop_spa.py`). The *shell* channel
  (the installer) only applies on reinstall. See [apps/desktop/OTA.md](../apps/desktop/OTA.md).

