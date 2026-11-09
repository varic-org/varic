# e2e — Varic's tests on the generic e2e engine

The engine is `packages/e2e-engine` (its README is the contract): `@playwright/test` underneath,
nothing Varic in it. This folder is everything Varic-specific: how to boot the app, how a test's
browser gets signed in, the written cases and the tests that automate them.

    npx playwright test -c e2e/playwright.config.ts --grep @smoke          # every PR (preflight)
    npx playwright test -c e2e/playwright.config.ts --grep @p0
    npx playwright test -c e2e/playwright.config.ts                        # all, incl. @regression and @bug
    npx playwright test -c e2e/playwright.config.ts --ui                   # watch / debug
    E2E_LANE=real E2E_REAL_BASE_URL=… E2E_REAL_API_KEY=… E2E_REAL_MODEL=… \
      npx playwright test -c e2e/playwright.config.ts                      # nightly / release: @real only

`python3` on PATH must have the backend's deps (the repo's `.venv`). `E2E_DIST` reuses a built UI.

Report in `e2e/.out/<run>/`: `results.json` / `results.csv` by case id, `summary.md` (counts,
failures, written cases with no test), `events.jsonl` (the live stream; also POSTed to
`E2E_EVENTS_URL` when set), `html/` (Playwright's report), a trace per failure.

| file | what |
|---|---|
| `playwright.config.ts` | `defineE2EConfig`: boot, adapter, cases, fake model, lanes |
| `boot.py` | the desktop profile's backend + a UI build, signed in, one local project, the seed world, the box helper — one per worker; on the real lane the project's AI is the lane's model ("My model") |
| `adapter.ts`, `bridge.ts` | each test's browser: session cookies, the stubbed `window.varic` bridge, the setup checklist seen |
| `cases/*.csv` | the written cases; a test names its case with `annotation: { type: 'case', description: '<id>' }` |
| `specs/*.spec.ts` | the tests; tags `@smoke` (every PR), `@p0`, `@regression` (nightly), `@bug` (pins a known product bug — red until fixed), `@real` (also on the real lane) |
| `fake_responder.py` + `fake_responder_lines.py` | the fake model's answers to Varic's own Test server probe (reusing `services/credentials_core/checks/fake_servers_harness.py`), over the engine's JSON-lines responder protocol |
| `fake_model_rules.json`, `model_scripts/*.json` | prompt rules and `[[stub:NAME]]` scripts for the fake model |
| `paths/*.json` | click paths the old AI testers recorded — reference when writing a new test |

**Fake AI vs real AI.** Fake (default): the repo's `claude` stub and the engine's fake model —
deterministic, free, seconds; use it whenever the test is about what Varic does with an answer.
Real: the project points at a real model, only `@real` tests run, and they assert outcomes (an
answer arrived, its cost shows), never wording. The real lane's agent test needs the Pi engine
installed on the machine.

**Selectors**: role + accessible name, label or text, scoped to a region when a name repeats.
A control a test can't name is an accessibility gap in the product — name it there.

**AI on the side, never in the run** (Stage 1 of `docs/AI_TESTING_PLAN.md`): on every `ready`
PR, CI's `ai-tests` job runs `infra/scripts/e2e_ai.sh` — the AI writer adds `specs/ai-*.spec.ts`
for a change under `apps/frontend/` or `packages/ui/` (kept only if they pass), the whole suite
runs, and on red the AI fixer repairs out-of-date tests and leaves real bugs red.
`ai-tests-publish` posts the report as one PR comment and pushes new/fixed tests to branch
`ai-tests/pr-<n>`. The model is the `E2E_AI_*` secrets (the owner's own server). Locally, for
uncommitted work: `E2E_AI_BASE_REF=HEAD E2E_AI_HEAD_REF=WORKTREE bash infra/scripts/e2e_ai.sh`.
`write-cases` / `triage` still draft notes for a human.
