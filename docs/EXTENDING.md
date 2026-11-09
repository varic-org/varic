---
status: live
summary: Where new behaviour goes — one table from goal to mechanism, plus the two rules (registry-by-key, and the seam triple) that keep the packages pluggable. Read this before adding a vendor, a harness, a surface, a node type or a route.
---

# Extending varic

This is the map. If you are adding something and it is in the table, follow that row; if it is
not, the last row tells you what to do.

The repo is organised by **seam**, not by layer. A seam is a swappable capability with three
roles: a **definition** (the interface), a **provider** (an implementation), and a **consumer**
(something that uses it through the definition). One role alone is not a seam — adding a
capability means designing all three. The corollary is the rule that keeps this true:
**nobody branches on an id.** No `if provider == 'openai'` outside that provider's own folder;
optional behaviour is an absent capability, never a stub that raises.

## Where new behaviour goes

| Goal | Mechanism |
|---|---|
| Add an HTTP model vendor | `services/llm_core/providers/<name>.py` — one MODULE, not a folder; `test_registry_contract.py` asserts a file named after the vendor exists, and that every vendor module is registered. Implement the completion and tool-round entry points against `base.py`, add the row to `registry.py` with its capabilities, add its catalog rows, and light it per R272 — **only** after a recorded real-model run. |
| Add a CLI/SDK harness | `services/llm_core/harnesses/<name>/`, mirroring the shape of `codex/` (call · env · events · limits · ns · runner · spawn). Pin its CLI in `infra/scripts/cli_versions.env`. |
| Add a model | Edit `services/model_catalog.json`, then `python3 infra/scripts/gen_model_catalog.py`. **Never hand-edit a generated copy** — there are three copies and a gate compares them. |
| Add a runner runtime | `services/runner/runtime/<name>.py`, registering a `RuntimeProfile` with its capability set. Declare capabilities; do not branch on the id. Note the dual-import contract in `main._seam_module` — the runner loads both as `runner.x` and flat `x`, and two spellings must not produce two registries. |
| Add a model-facing tool | `services/llm_core/tools/`, and register it where the harness builds its toolset. Jail limits live in `tools/limits.py`. |
| Add a surface to vendor routing | Wire it through `vendor_loop_serves`, add its surface key, and light it per R272 with its own recorded proof. |
| Add an HTTP route | A module in `services/backend/devtools/api/`, imported in `api/__init__.py`'s tail. **The tail's order is the route-registration order** and carries `# isort: off`; append rather than insert unless you mean to change matching precedence. |
| Add a workflow node type | `services/backend/agentbuilder/nodes/` — a class implementing the `NodeExecutor` protocol, wired into `build_node_registry`. A node a project cannot run refuses **by name**, with a reason. |
| Add a database engine | `services/integrations/database/<id>.py` exposing `ENGINE = Engine(...)` (id, name, default port, driver import name, `connect`/`fetch`/`run_write`/`refusal`). The registry walks the folder — no list to append — and the catalog, the Engine select and the node dispatch pick it up. Still by hand, and accepted: the driver pin in `services/backend/requirements.txt`, the `bundle-python.sh` verify list, and one live proof (a compose service + a preflight line, like `test_live_mysql.py`). A vendor mark in `packages/ui` is optional. |
| Add an MCP preset | `services/integrations/mcp/<id>.py` exposing `PRESET = Preset(...)` — a fact sheet (name, blurb, address, which header carries the token, help). No code, no driver, no other edit: Browse connections lists it and the form fills itself from it. A vendor mark is optional. |
| Add a connector manifest | `services/backend/agentbuilder/integrations/` — the backend's manifests and capabilities (GitHub, database resolver adapters); write the module and import it in the self-registering block. Not where engines or presets live. |
| Add a celery task | `services/backend/devtools/tasks/`, re-exported from `tasks/__init__.py` so autodiscovery sees it. |
| Add a UI component | `packages/ui` if two apps could use it; the app's own tree if not. **Never import `@chakra-ui/react` in app code** — ESLint enforces it, and there are zero exceptions left. |
| Change a vendor quirk or workaround | Inside that vendor's folder only, with the lesson written on the line. The three that cost the most: gpt-5.x refuses tools without `reasoning_effort:'none'`; Gemini needs `thoughtSignature` round-tripped; Google's `responseSchema` is an OpenAPI subset and 400s on `additionalProperties`. |
| Add a premium (enterprise-edition) feature | **Not in this repository.** Varic is open core: this tree is the whole community edition, and premium code lives in the private repository behind one seam. Backend: `services/backend/config/ee.py` — with `VARIC_EE_PATH` set, `INSTALLED_APPS` gains the `varic_ee` app and `/api/ee` mounts its router; unset, nothing is added and nothing imports it. Frontend: the `@ee` alias (`apps/frontend/ee.alias.mjs`, `src/ee/types.ts`) — the private entry when set, the community stub otherwise; `App.tsx` renders its routes. Core code asks `ee.edition()` / `@ee`'s `edition`, never a feature by name, and never imports `varic_ee`. Set-and-missing fails the boot or the build naming the path. |
| Change user-facing behaviour | Propose a requirement shard in `docs/requirements/` in the **same** change (`status: proposed`). You never bless your own work. |
| See what this box will actually route | `python -m llm_core.providers` prints the surface×vendor grid for THIS process, with the reason on every dark cell — which of the two dark-launch keys withheld it. `--json` for a script. Reads no key and makes no call, so it is safe on a production box. |
| Anything not listed | Ask where the seam is before writing the code. If the answer is "there isn't one", that is the change — add the definition first, then the provider, then the consumer. |

## The two things that will bite you

**1. A gate that names a file stops checking the moment the code moves.** Several gates here
read source by path or glob a family. When you move or rename anything, grep the tests for
`glob(`, `listdir`, `read_text()` and `__file__` **before** you move, not after — a stale
path usually fails loudly, but a stale *glob* silently matches nothing and the assertion
passes over an empty haystack. The 2026-09-06 restructure found five of these.

**2. Relative imports inside a package mean something different from what they meant flat.**
`from .x import y` in `devtools/api/foo.py` reads `devtools/api/x.py`, not `devtools/x.py`.
When both exist, the answer is whichever one actually defines the names on the line. If a
module aliases an import (`from . import knowledge as api_knowledge`), the alias is telling
you where it came from — believe it.

## Before you open a PR

`docs/CONTRIBUTING.md` has the full list. The short version: the rulebook
(`CODEBASE_RULEBOOK.md`) is binding, files stay under 500 lines, CI runs when a maintainer
adds the `ready` label, `known_failures.txt` may only shrink, and any doc you add or
materially change needs its `docs/INDEX.md` line in the same commit.
