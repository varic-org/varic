---
status: live
summary: How varic is put together — one runner, one backend on two profiles (hosted and desktop), what lives where, how the contract is kept honest, and the structural debt a newcomer will hit.
---

# Architecture

Read this before your first change. It explains the one design decision everything else
follows from, and it is honest about where the codebase does not yet match its own ideas.

Companion documents: [CONTRACT.md](CONTRACT.md) is the authoritative HTTP surface between
the runner and its control plane; [CONTRIBUTING.md](CONTRIBUTING.md) is how to actually
land a change; `CODEBASE_RULEBOOK.md` at the repo root is the convention checklist.

---

## 1. What the product is

Varic turns tickets into pull requests. A user registers any git repository as a
**Project**, writes or dictates **Tickets**, and a **runner** clones the repo, reads its
`CODEBASE_RULEBOOK.md`, executes the tickets with a coding agent, and opens PRs. Around
that core sit a chat surface, **Workstreams** (a branch built by chatting with one builder
agent, then shipped as a pull request), and a **Workflow** builder for multi-step agent
pipelines.

It ships two ways: a hosted web app, and a desktop app that runs the whole thing on the
user's own machine against their own subscription.

## 2. The keystone: one runner, one backend, two profiles

This is the decision the repository is shaped around.

```
                    ┌──────────────────────────┐
                    │   apps/frontend (React)  │   ONE UI, compiled once
                    └────────────┬─────────────┘
                                 │ /api/devtools
                    ┌────────────▼─────────────┐
                    │   services/backend       │   ONE backend (Django + ninja)
                    │                          │
                    │   hosted profile         │   Postgres, Redis, celery
                    │   desktop profile        │   one SQLite file, threads,
                    │                          │   inside the desktop app
                    └────────────┬─────────────┘
                                 │  CONTRACT.md — the frozen surface (C1–C12)
                    ┌────────────▼─────────────┐
                    │     services/runner      │   ONE implementation
                    └──────────────────────────┘
```

The desktop app starts the same Django code on its **desktop profile**
(`config.settings_desktop`): one SQLite file, no Postgres, Redis, celery or Docker. Background
work runs on threads (`core/background.py`) with a scheduler thread (`core/scheduler.py`), and
a project's folder is read in-process through `host_agent`
(`devtools/box_transport/inproc.py`).

**Workspace kind.** Where work runs is a fact of the workspace, derived from which backend
serves it (`local_box.plane()`), never stored per project: a **personal** workspace lives on
the desktop profile (this computer, no account), a **team** workspace on a hosted server. The
desktop app lists both; a team workspace opens as the hosted server's own web UI in a view
inside the same window (`apps/desktop/lib/cloudview.js`). Nothing crosses between the two.

**The non-negotiable invariant, quoted from [CONTRACT.md](CONTRACT.md):** the runner never
branches on cloud-vs-local internally. It knows only a base URL and the `execution_mode`
field that arrives on each claim. There is no `if local:` sprawl in `services/runner/main.py`. Nor
does it know which backend profile answered.

## 3. The map

| Path | What it is |
|---|---|
| `apps/frontend` | The React SPA. One build, served on both backend profiles. Chakra v3 via `@varic/ui`. |
| `apps/control-panel` | Ops console (control.varic.ai). Separate, smaller React app. |
| `apps/desktop` | Electron shell. Plain JS. Spawns the backend (desktop profile) and the runners as child processes and bundles a Python runtime and the agent CLIs. |
| `apps/docs` | The public documentation site. VitePress, static build. Standalone package, not a workspace member. |
| `services/backend` | Django + django-ninja. The one backend, on two profiles: **hosted** (Postgres, Redis, celery) and **desktop** (`config.settings_desktop`, started with `python -m proc_core.tether gunicorn -c config/gunicorn_desktop.py config.wsgi`): the same code on one SQLite file with no Redis, celery worker or Docker, background work on threads. The desktop profile is what the desktop app runs. Apps: `devtools` (the big one — its HTTP surface is `api/`, one module per bounded context, plus `preview/ extension/ harness/ tasks/ tools/ prompts/ models/ schemas/ cage/`), `agentbuilder` (workflows), `opsconsole`, `core`. |
| `services/runner` | The worker. Claims a job over `CONTRACT.md`, runs the coding agent in a git worktree, pushes a branch, opens a PR. Deploys standalone. Its harness adapters live in `runtime/` behind a capability-declaring registry — **nothing branches on a runtime id.** |
| `services/renderer` | The render sidecar: Chromium for the hosted profile's chat PDFs, in its own image and a container with no network, reached over a unix socket (`devtools/browser_renderer.py`). Stdlib + playwright; no Django, no secrets. The API image carries no browser. |
| `services/llm_core` | **The one model layer, shared by the backend and the runner.** Organised by SEAM, not by layer: `providers/` is the HTTP vendor axis (anthropic · openai · google, one file each behind `base.py` and a `registry.py`), `harnesses/` is the CLI/SDK agent axis (claude · codex), and `prompts/ tools/ refscope/ catalog/ consul/ runtime/` are the rest. Call sites import capabilities from the package (`from llm_core import agent_sdk`), never a location. |
| `services/{lessons,knowledge,plans,resolver}_core` | Small shared, pure, Django-free packages. |
| `packages/ui` | `@varic/ui` — the design system. App code must never import `@chakra-ui/react` directly (ESLint hard-fails). |
| `packages/shared` | Shared types + ops API client. |
| `infra/scripts` | Gates and ops tooling — `preflight.sh`, `test_gate.py`, `release.sh`, `check_api_parity.py`, `gate_audit.py`. |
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

**Import roots.** `services/` is the Python import root — `runner`, `llm_core`
and the `*_core` packages are imported as top-level names, and Django's
runner is invoked from `services/backend/` so its apps are `devtools.x`, not
`backend.devtools.x`. This is convention, not packaging: it works because the cwd or
`PYTHONPATH` is set correctly, which is why scripts under `infra/` insert paths by hand.

## 4. Data and state

- **Hosted profile:** Postgres (`db`), Redis (`redis`), celery workers (`celery`,
  `celery-beat`, and on prod `celery-checks` for Test server's `checks` queue). Brought up
  with `docker-compose up`.
- **Desktop profile:** one SQLite file, `<userData>-backend/varic.sqlite3` (WAL, every
  transaction `BEGIN IMMEDIATE`), job logs and attachments beside it; no Redis, no celery.
  One server per data folder. `manage.py desktop_migrate` runs before the server starts: it
  refuses data a newer app has used and copies a database it is about to migrate. An app from
  before this backend kept its data in `<userData>/orchestrator.db`; that file is left on disk
  and never opened.
- **Runner:** stateless per job. It works in a throwaway git worktree and reports
  everything back over the contract.

## 5. How the contract is kept honest

There is one backend, so there is nothing to mirror. What can still drift is a client that
ships on its own schedule:

1. **`docs/CONTRACT.md`** — the frozen C1–C12 surface, with two independent version
   counters (runner↔backend, and the desktop shell pair). Prose, but authoritative.
2. **`infra/scripts/check_api_parity.py`** — static, in preflight. (A) every path the
   frontend calls is a route the backend declares; (B) every endpoint row in
   `docs/CONTRACT.md` is a backend route on that method. Catches the button that 404s and the
   endpoint a deployed runner still calls — both invisible to lint, typecheck and build.
3. **`infra/scripts/e2e_desktop_backend.py`** — boots the desktop profile the way the app
   does and runs the real runner against it.
4. **Shared code.** `llm_core`, `lessons_core`, `knowledge_core`, `plans_core` and the other
   `*_core` packages are imported by the backend, the runner and the box agent. Reach for
   extraction before a second copy.

## 6. Where the gates are

| Gate | Runs | Covers |
|---|---|---|
| `ruff check` / `ruff format --check` | pre-commit + CI (`python`, ~15s) | All Python. Config and reasoning in `[tool.ruff]` in the root `pyproject.toml`. |
| `eslint` | pre-commit + CI (`frontend`) | Design-system bans only, deliberately. |
| `check_file_size.py` | pre-commit + CI (`python`, ~1s) | 500-line ceiling — a new file over it fails; the three files already over are baselined at their size and may only shrink. Covers TS and Python (ruff has no file-length rule). |
| `tsc --noEmit` | CI (`frontend`) | All four TS projects, `strict`. |
| `infra/scripts/test_gate.py` | CI (`tests`, ~15m, PRs) | **Discovers** every hermetic suite plus the Django apps — 7,400+ tests. Green is held by `infra/scripts/known_failures.txt`, which may only shrink. |
| `infra/scripts/preflight.sh` | CI (`preflight`, ~11m, PRs with the `ready` label) | Real-stack golden journeys: boots the backend (desktop profile) and the runner against a fixture repo, drives headless Chromium (`infra/scripts/journeys/`), asserts which branch moved. |
| `infra/scripts/gate_audit.py` | inside preflight | The requirement registry — every blessed requirement in `docs/requirements/` has a live test that a gate really runs. |

The distinction that matters: **`test_gate.py` discovers, `preflight.sh` enumerates.** That
is not an inconsistency. Golden journeys cannot be discovered — they need a booted stack —
so they are named by hand. Unit suites can be, so they are.

## 7. Known structural debt

A new engineer will hit these in week one. They are written down so nobody has to
rediscover them, and none of them is a secret.

- **Three files are still over the 500-line ceiling:** `services/runner/main.py` (4,222),
  `llm_core/harnesses/claude/agent_sdk.py` (732) and `infra/scripts/gate_audit.py` (504).
  They are grandfathered in `infra/scripts/file_size_baseline.txt` and **may only shrink**.
  Everything else is under the ceiling, and a new file over it fails.
- **`devtools` is a god-app** — smaller than it was, and still one. Its models were split
  one-per-module under `devtools/models/`, and on 2026-09-06 its seven flat families became
  packages (`api/` — 68 modules today, one per bounded context — plus `extension/ harness/
  tasks/ prompts/`; `preview/` and `tools/` have since gone). What has NOT changed is the thing
  that makes it a god app: it still mixes auth, workspaces, tickets and runs with **no service layer**,
  and `agentbuilder` still imports it 54 times, 64 of those hits into `devtools.models`.
  That cycle is the real blocker to reasoning about either app alone; the directory layout
  was only the part you could see. `agentbuilder`'s `integrations/` remains the pattern to
  copy — a manifest, a registry, and a contributor story written down.
- **One file exists in three copies.** `model_catalog_gen.py` is byte-identical in
  `services/backend/devtools`, `services/runner` and `services/llm_core/catalog`. It is generated
  (`infra/scripts/gen_model_catalog.py`) and drift-checked, so it is managed.
- **The frontend has no component tests.** ~39k lines of React, zero. Browser coverage comes
  from preflight's Chromium journeys only.
- **`requires-python` says `>=3.10` and is wrong.** CI, every Dockerfile and the bundled
  desktop runtime are all 3.12, and ruff targets `py312`.
- **15 quarantined tests** in `infra/scripts/known_failures.txt`, each with a written reason.
  Most are tests that predate a deliberate product change.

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
- **Runner** — deploys standalone onto a provisioned box; it ships only `services/runner`,
  which is why that package must not import the other services.

