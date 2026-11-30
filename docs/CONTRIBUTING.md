---
status: live
summary: How to land a change in varic — setup, the gates and when each runs, where tests go, branch and commit conventions, and the two bookkeeping rules (requirement registry, docs index) that are enforced by CI rather than goodwill.
---

# Contributing

Start with [ARCHITECTURE.md](ARCHITECTURE.md) — one read, and most of this file stops being
surprising. `CODEBASE_RULEBOOK.md` at the repo root is the convention checklist, and it is
the only source of truth for "how this codebase does it". Do not invent rules that are not
in it; if a change needs one, propose the rulebook edit in the same PR.

---

## 1. Setup

The full walk-through is the README's [First-time setup](../README.md#first-time-setup) —
`/setup` in Claude Code does all of it. By hand:

```bash
cp .env.example .env                # gitignored; compose aborts without it
key=$(openssl rand -base64 32 | tr '+/' '-_'); perl -pi -e "s|^CREDENTIAL_ENCRYPTION_KEY=\$|CREDENTIAL_ENCRYPTION_KEY=$key|" .env

npm ci
npm ci --prefix apps/desktop        # the desktop app is a standalone package
npm ci --prefix apps/extension      # so is the Chrome extension
npm ci --prefix apps/docs           # and the docs site (only needed to work on the docs)
pip install -r requirements-dev.txt # ruff, pinned — the pre-commit hook needs it

docker compose up --build           # web stack (browser app, cloud projects); migrations run on boot
docker compose exec backend python manage.py createsuperuser
# optional: seed .claude/tickets/*.md into a project you already created
docker compose exec backend python manage.py seed_devtools --project-id <id>

bash apps/desktop/dev.sh            # the desktop app — NOT `npm run dev`; starts the stack above if it is down
```

Running a server rather than a dev stack: [SELF_HOSTING.md](SELF_HOSTING.md).

Two things that catch everyone:

- **Run the repo's launcher, don't reconstruct the command.** `apps/desktop/dev.sh` makes
  the Python venv the app's backend runs in, builds the web UI when it is missing or stale,
  stages the pinned agent CLIs and sets the environment the app reads; `npm run dev` in that
  directory is not equivalent.
- **The desktop app starts its own backend.** It runs `services/backend` on its desktop
  profile (one SQLite file, no Docker, no Redis). The compose stack is the hosted profile: the
  browser app, and the server the app signs in to and lists cloud projects from on the `local`
  lane. The app opens on that sign-in — use the account you made with `createsuperuser` above.
  `dev.sh` runs `docker compose up -d` when that server is not answering
  (`VARIC_DEV_NO_STACK=1` skips it).

## 2. The gates, and when each runs

Nothing here is advisory. Every one of these fails a PR.

| Gate | Where it runs | Time | What it does |
|---|---|---|---|
| `ruff` | pre-commit (staged `.py`) + CI `python` | ~15s | Lint + format. `npm run lint:py`, `npm run format:py`. |
| `eslint` | pre-commit (staged `.ts/.tsx`) + CI `frontend` | — | Design-system bans. |
| `tsc`, build, palettes | CI `frontend` | ~1m | All four TS projects, `strict`. |
| `test_gate.py` | CI `tests` | ~15m | **Discovers** every test — 7,400+. |
| `preflight.sh` | **your machine**, then the maintainers' CI | ~11m | Real-stack golden journeys. |

**Two repositories, one gate.** The public repository (`varic-org/varic`) is an export of the
maintainers' one. On a public PR, CI is the **quick checks** workflow: the first four rows,
on GitHub's hosted runners, on every push, with no secrets. It does **not** run `preflight`,
the renderer check or the AI tests — those need the maintainers' machines and keys. A maintainer
imports an accepted PR into their repository, where the full pipeline runs once more (there it
waits for the `ready` label, which only they can add; a later push does not re-trigger it, the
label is removed and added back). A green quick-checks run means *worth importing*, not *shipped*.

### Before you open a PR

Nothing here is optional for a code change; a PR that skipped it gets one reply asking for it.

```bash
npm run check                       # eslint + tsc + palettes
ruff check . && ruff format .       # python
infra/scripts/test_gate.py          # every unit test (~15m; needs Postgres for the Django apps)
infra/scripts/test_gate.py --suite runner    # one suite while iterating
infra/scripts/preflight-docker.sh   # the real-stack gate, pinned — REQUIRED for anything under apps/ or services/
infra/scripts/preflight.sh          # the same gate on YOUR python/node/chromium (see below)
```

`preflight` ends with one line — `preflight: PASS <commit> <time>` — paste it into the PR
template's *Gates* section. `+dirty` on the commit means the tree had uncommitted changes when it
ran; run it again on what you actually pushed. A docs-only or comment-only change may skip
preflight and say so in that field.

**Prefer `preflight-docker.sh`.** `preflight.sh` reads the host's python, node and chromium,
so its verdict depends on the machine. On 2026-08-27 a Python **3.14** venv turned it red for
~20 minutes with `AttributeError`s inside `django/test/client.py` — Django 5.0 supports
3.10–3.12 — on journeys that had nothing to do with the change, and the only way past it was
`SKIP_PREFLIGHT=1`. A gate that answers differently per machine, whose escape hatch is turning
it off, is not a gate. The container pins **3.12**: the same version `.github/workflows/ci.yml`
pins and `services/backend/Dockerfile` builds on.

The host script still works and is what runs *inside* the container — one gate, two ways in.
If you run it directly it now refuses fast (1s, not 20 minutes) on an interpreter CI does not
test, and names the one to use.

## 3. Adding a test

**Just add the file.** `test_gate.py` discovers it — there is nothing to register. This is
recent; if you find a doc telling you to wire a module into `preflight.sh`, that doc is
stale for unit tests. Golden journeys still go in `preflight.sh`, because a booted stack
cannot be discovered.

Where the file goes: a `tests/` package beside the code it tests — `services/runner/tests/`,
`services/llm_core/**/tests/`, `services/backend/<app>/tests/`, `infra/scripts/tests/`.
Browser journeys live in `infra/scripts/journeys/` and are named in `preflight.sh`.

### If your test fails for a reason you did not cause

`infra/scripts/known_failures.txt` quarantines tests that are known-broken, each with a
written reason. The list **may only shrink** — the gate fails if a listed test starts
passing, so a fix cannot be silently absorbed. Do not add a line to make a red build green.
Add one only when the failure is understood, recorded, and owned.

## 3b. Splitting a file that is over the ceiling

`infra/scripts/check_file_size.py` caps files at 500 lines, and a few files are grandfathered
in — they may shrink, never grow. Sooner or later you will need to split one. Do not eyeball
the diff: a 400-file "code moved" change is unreviewable by reading, which is exactly how a
dropped definition or a quietly edited body gets through.

Capture the shape first, split, then prove nothing changed:

```bash
# BEFORE you touch it
infra/scripts/refactor_guard.py capture --out /tmp/sig.json services/runner/main.py

# ... split the file ...

# AFTER — point it at every file the code could have landed in
infra/scripts/refactor_guard.py verify --sig /tmp/sig.json services/runner/ \
    --scope services infra
```

It compares definitions structurally, not textually, so relocating and reformatting are
invisible while real edits are not. The verdicts:

| verdict | meaning |
|---|---|
| `MISSING` | a definition that existed before is now nowhere. The core proof. |
| `CHANGED` | a body differs. A split must not edit — that is a behaviour change hiding in a "code moved" diff. |
| `DECORATORS` | body identical, decorator differs. Expected when rewiring a route surface; otherwise a decorator was dropped. |
| `DUPLICATED` | the same definition now exists in two modules. |
| `UNBOUND` | a name other modules reach *through* this one no longer resolves on it (with `--scope`). |

Capture from a copy that keeps the **original filename** (`git show main:a/b/chat.py > /tmp/chat.py`).
`UNBOUND` matches the module back to the tree by filename; a copy called `orig.py` is silently
unmatched and the check reports nothing.
| `REQUALIFIED` | a call routed through a namespace view — the move itself, not an edit. Informational. |

Splitting a **test** module moves methods between `TestCase` classes, so
`RulebookTestCase.test_x` becomes `RulebookLifecycleTest.test_x` and a class-qualified
census calls all of them missing. Pass `--flat` there: it keys methods by bare name, the
same census unittest performs when it discovers tests. Note `--flat` is a **verify** flag
only; `capture` rejects it.

Distributing a `TestCase`'s methods across several classes also reports **one `CHANGED`
on the class node itself**, and that one is expected: a class node hashes its children, so
no partition of a 500-line class can preserve it. It is a real non-change only when every
**method-level** definition is byte-identical and the union of the new classes' members
equals the original set exactly — say so in the PR, with the numbers. A `CHANGED` on a
*method*, or any `MISSING`, is a break. Do not reason your way past those two.

**The number that actually proves a test split** is not the guard, it is the test count.
Measure the baseline by restoring the original module from `main` under a temp name and
running it; then run every new module together in ONE process. Equal totals, or the split
silently dropped tests — which is the failure mode the whole exercise exists to prevent,
because it looks exactly like success.

If the split routes some code through a **second** module it created (a handler
reaching `web_preview.` rather than the parent `web.`), name it with `--ns web_preview`.
That set is applied to both sides of the comparison, and it has to be: normalising the
two sides differently is a comparison that measures nothing.

`REQUALIFIED` is the one to understand. This repo splits by leaving the original module in
place and routing moved code back through it, so a body that called `helper()` now calls
`chat.helper()`. That is a genuine AST difference and a genuine non-change; 111 of the 151
definitions in the `web.py` split are exactly this. It is reported, not counted as a failure.

**The split shape itself:** flat prefixed siblings (`web_*.py`, `boot_*.py`, `verify_*.py`),
not a subpackage — about 60 already exist and consistency beats preference. Where tests
monkeypatch the module, add a late-bound `*_ns.py` view (see `agentbuilder/rb_ns.py`) and
route **every** name through it, imports included: importing a name by value into a sibling
freezes it at import time, the test's patch lands on the parent, and the test keeps passing
while pinning nothing.

**A late-bound view fixes READS, not WRITES — and the difference costs a red suite.**
Module state that a test sets by *assignment* (`module._rg_probe = (fake, None)`, not
`mock.patch`) must stay in the module the test names. Re-exporting it from a sibling gives
the writer and the reader two different bindings: the assignment lands on the parent, the
sibling keeps reading its own copy, and the fake is silently ignored. `global` forces the
writer into the defining module anyway, so the state and everything that mutates it travel
together or not at all. Same for a name imported *by value* on purpose (a sentinel whose
semantics are identity), and for anything evaluated at module scope in a leaf — a
view-routed read there imports the half-built parent from inside its own import.

**TypeScript has its own guard, and regexes are banned outright.** Use
`infra/scripts/refactor_guard_ts.mjs` (`capture` / `verify`), which runs the TypeScript
compiler API — the same parser `tsc` uses, already in `node_modules`. Splitting
`devtoolsService.ts` by pattern-matching `export type …` produced **69 exported types from
an original 66**, three of them silent duplicates, and dropped an import; typecheck caught
it by luck, not by method. Its extra verdict is `UNEXPORTED` — a declaration that survived
but stopped being exported, invisible to any census that only counts declarations and fatal
at every import site.

One trap, and it costs a whole re-run: **the TS guard fingerprints a declaration including
its modifiers**, so putting `export` in front of a `function` you merely moved reports
`CHANGED` — a real edit and a moved body become indistinguishable exactly when you most
want to tell them apart. Leave the declaration byte-identical and export it from a trailing
`export { … }` / `export type { … }` block instead, the shape `WorkflowsTab/context.ts`
already uses. Done that way the guard is clean on the first run.

**The TS split shape** is a directory, not flat siblings: `SettingsTab.tsx` → `SettingsTab/`
with `index.tsx` as the composed shell plus one sibling per section, so every call site's
`from './SettingsTab'` keeps resolving and the diff never touches imports. Shared constants
go in a leaf (`options.ts`) that imports nothing from the family, so the siblings sharing it
cannot form a cycle. Precedents: `WorkflowsTab/` (2,218 → 51), `SettingsTab/` (1,760 → 229).

## 4. Branches, commits, PRs

- **Branches:** `feat/`, `fix/`, `docs/`, `chore/`, `ci/`, `bless/`, `release/` + a
  kebab-case slug. (`feat/<slug>-j<jobid>` is the *runner's* naming for branches it
  generates — not yours.)
- **Commits:** conventional-commit style, `type(scope): imperative subject`. Keep the
  subject under ~72 chars. Body only when it earns its place — explain *why*, since the
  diff already shows *what*.
- **PRs:** say what changed, what you verified, and what you deliberately left out. This
  codebase's comments and PR bodies carry a lot of hard-won reasoning; adding to it is
  part of the work, not overhead.
- **Worktrees:** long-running work goes in `.claude/worktrees/<slug>` (git worktrees off
  `main`). Excluded from lint, tests and scans.

## 5. Two bookkeeping rules that CI enforces

Both look like paperwork and are not — each exists because its absence caused a real
failure.

**The requirement registry** (`docs/requirements/`). Any change that adds or alters
user-facing behavior must state, in the PR, what must now stay true; a maintainer turns
that into a requirement shard with `status: proposed`. The registry is kept **outside
version control** (the folder is gitignored behind its `.gitkeep`; the shards live on the
maintainers' machines), so outside PRs describe the requirement and do not carry the shard.
**You never bless your own work** — a human sets `status: blessed`, and only blessed shards
gate. `infra/scripts/gate_audit.py` checks that every blessed requirement has a real test
that a gate really runs; it is strict and ratcheted on a maintainer's checkout, and a no-op
in a checkout with no shards.

**The docs index** (`docs/INDEX.md`). Any change that creates a doc, supersedes one, or
materially changes its status updates that doc's line in `INDEX.md` **in the same turn**.
New docs carry `status:` and `summary:` frontmatter. Enforced by
`infra/scripts/tests/test_docs_contract.py` — a skipped line fails CI, not just this prose.

## 6. Working with agents in this repo

Varic is built largely by agents, and the repo has machinery for it that a human
contributor should recognize:

- **`CLAUDE.md`** is loaded on every agent turn. It carries the routing protocol and the
  mandatory rulebook check. It is expensive real estate — anything added there is paid for
  on every task.
- **`.claude/hooks/require_commit_prep.sh`** blocks a bare `git commit` from an agent and
  routes it through the `/commit-prep` skill, which reviews the diff first. Humans
  committing at a terminal are unaffected.
- **`.claude/workflows/*.js`** are deterministic multi-agent choreography scripts. A run
  costs real money (50k–1M tokens), so they are opt-in.
- **`.claude/worktrees/`** is excluded from every scan and lint config, because a worktree
  is a full copy of the repo and would otherwise double-report every file.

## 7. Before you open the PR

- `npm run check` and `ruff check .` are clean.
- The CLA check is green. On your first PR the bot comments; reply with the sentence it
  quotes ([CLA.md](CLA.md)).
- New behavior has a `proposed` requirement shard.
- New or changed docs have an `INDEX.md` line.
- You ran the thing. Green tests are necessary, not sufficient: for anything user-facing,
  exercise the real path in the running app. If you could not, say so in the PR rather than
  implying you did.
