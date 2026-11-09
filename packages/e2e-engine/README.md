# e2e-engine — written test cases as Playwright tests, for any web app

A thin layer on the standard runner, `@playwright/test`: nothing here knows any one product.
A project plugs in with one config file, a boot command, an optional adapter and its cases.
The same engine is meant to run later as a product feature (cases stored, runs streamed, results
shown, Slack told), so every run already emits a **stable event stream** and a **stable result
document**.

No AI runs inside a test. AI works around the run: it writes specs for a change and keeps only
the ones a real run passes (`write`), sorts a red run's failures and repairs the out-of-date
tests (`fix`), and still drafts notes for a human (`write-cases`, `triage`).

## Use

```ts
// e2e/playwright.config.ts
import { defineE2EConfig } from 'e2e-engine'

export default defineE2EConfig({
  name: 'my-app',
  boot: { command: ['npm', 'run', 'dev'], url: 'http://127.0.0.1:3000', timeoutS: 120 },
  //  or: { command: ['python', 'boot.py'], ready: '^READY (?<baseURL>\\S+) (?<state>\\S+)$' }
  adapter: './adapter.ts',          // optional
  cases: './cases/*.csv',           // id,title,priority[,status] — status=retired rows ignored
  fakeModel: { scripts: './model_scripts', rules: './fake_model_rules.json', responder: ['python', 'fake_responder.py'] },
  lanes: { real: { requires: ['E2E_REAL_BASE_URL', 'E2E_REAL_API_KEY', 'E2E_REAL_MODEL'] } },
  ai: {
    command: [],                    // write-cases/triage: any CLI that reads a prompt on stdin
    paths: ['web/src/'],            // write: only a change under these gets new tests
    context: ['specs/helpers.ts'],  // write: read before writing (helpers, conventions)
  },
  prepare: {                        // optional: once per run, before any worker boots
    command: ['npx', 'vite', 'build', '--outDir', '{out}/dist'], cwd: '../web',
    env: { APP_DIST: '{out}/dist' },  // exported to every boot; prepare is skipped if all are set
  },
})
```

Paths are relative to the config file, and the boot and responder commands run in its folder.
Also: `testDir` (`./specs`), `drafts` (`./drafts`), `retries` (CI ? 2 : 0), `workers` (2, or
`E2E_WORKERS`, or `--workers`), `timeoutS` per test (120), `boot.stopGraceS` (10); `forbidOnly`
is on when `CI` is set. The package is
CommonJS TypeScript run by Playwright's own transform, so a config in any project loads it.

    npx playwright test -c e2e/playwright.config.ts --grep @smoke
    E2E_REAL_BASE_URL=… npx playwright test -c e2e/playwright.config.ts --project=real
    npx e2e-engine init --dir e2e --url http://127.0.0.1:3000
    npx e2e-engine write-cases --config e2e/playwright.config.ts [--base origin/main] [--head HEAD]
    npx e2e-engine triage --out e2e/.out/<run>
    npx e2e-engine fake-model --port 0 [--scripts DIR] [--rules FILE] [--responder 'CMD ARGS']

Everything Playwright offers stays: `--workers`, `--retries`, `--shard`, `--ui`, `--headed`,
the HTML report, traces.

## AI writer and fixer

    npx e2e-engine write  --config C --ai-out D [--base origin/main] [--head HEAD|WORKTREE]
    npx e2e-engine fix    --config C --ai-out D --failed <red run's out> [--base …] [--head …]
    npx e2e-engine report --ai-out D [--failed <run's out>]     # exit 1 = still red

The model is any server on either wire, from the environment only: `E2E_AI_BASE_URL`,
`E2E_AI_API_KEY`, `E2E_AI_MODEL`, `E2E_AI_WIRE` (`openai` | `anthropic`), `E2E_AI_TIMEOUT_S`.
Every prompt is redacted first, and the app under test never sees an `E2E_AI_*` variable.

- **write** reads the change under `ai.paths` and asks for at most 3 new `ai-*.spec.ts` files.
  Each is checked before it runs (imports `e2e-engine`, names a case, has an `expect`; no
  `.skip/.only/.fixme/.fail`, `waitForTimeout`, `.locator`/`$`, `catch`), run alone, and repaired
  from the failure and the page snapshot, 3 tries at most. Only a passing spec is kept; a new
  case id goes to `ai.csv` beside the cases.
- **fix** asks, per failed test, `stale` (the change explains it), `bug` or `unsure`. A stale
  test's repair is applied only if it breaks no new rule, keeps every `expect`, expects no
  text the change did not add, and passes a real run; otherwise the test is put back and the
  failure counts as a bug. A flaky test is reported without asking.
- **report** writes `ai-report.md` (a PR comment) and `ai-report.json` (counts, model calls and
  time). It is red while any failure is not a repaired stale test. An unreachable model is
  recorded, never thrown: the result is then the plain run's.

## Writing a test

```ts
import { test, expect } from 'e2e-engine'

test('A question gets an answer with its cost', {
  tag: ['@p0', '@smoke'],                        // @real: also runs on the real lane
  annotation: { type: 'case', description: 'CHAT-ASK-IN-PROJECT-001' },
}, async ({ page, app, goto, fakeModel }) => {
  await goto('/chat')
  await page.getByRole('textbox', { name: 'Message' }).fill('hello')
  await page.getByRole('button', { name: 'Send' }).click()
  await expect(page.getByRole('button', { name: /^Cost / })).toBeVisible({ timeout: 60_000 })
})
```

Fixtures:
- `app` (worker): `{ baseURL, state, lane, model: { url, key, name }, out, workerIndex }`. **Each
  worker boots its own app** (fresh data per worker); the boot gets `E2E_*` env (below),
  `E2E_WORKER=<n>` and `E2E_OUT=<out>/worker-<n>`, never `E2E_EVENTS_*`. A boot error carries the
  last 30 lines of the boot's output and is saved to `<out>/boot-error.txt`; every later worker
  of the run fails at once with it instead of booting again. A test that starts after its app
  died fails at once with "app exited" and the log tail.

**The boot contract.** The boot runs in its own process group with stdin a pipe the worker holds
open and never writes. **A boot must exit when its stdin closes** (EOF): that happens however the
worker ends, SIGKILL included, and is the only guarantee nothing outlives a run. At a normal end
the engine also sends the group SIGTERM, waits `boot.stopGraceS`, then SIGKILL — but a process
that left the group (its own `setsid`, a daemon, a container) is reached only through the tether.
- `fakeModel` (worker): `{ url, calls(sinceMs?) }` — the built-in fake model (both lanes run it);
  `calls()` items are `{ at, method, path, body }` (`at` = epoch ms), also logged to
  `<out>/fake_model-worker-<n>.jsonl`.
- `page` / `context`: from the adapter (`newContext`), `baseURL` set.
- `goto(path)`: adapter's `url(app, path)` (default `baseURL + path`).
- `api(method, path, body?)`: same session as the page; returns `{ status, ok, json, text }`.
- `unique(prefix)`: `prefix-<8 hex>`.
- `newContext()`: a second signed-in browser through the adapter (closed after the test).

Selectors: role + accessible name / label / text. No CSS, no coordinates, no `waitForTimeout`.

## Adapter (optional module, default export)

```ts
export default {
  async newContext(browser, app) { … return context },   // e.g. cookies from app.state
  url(app, path) { return app.baseURL + path },
  async beforeEach(page, app) {}, async afterEach(page, app) {},
}
```

## Lanes: fake AI vs real AI

| env to boot + tests | fake (default) | real (`--project=real`) |
|---|---|---|
| `E2E_LANE` | `fake` | `real` |
| `E2E_MODEL_URL` | the fake model's `/v1` | `E2E_REAL_BASE_URL` |
| `E2E_MODEL_KEY` / `E2E_MODEL_NAME` | `fake-key` / `fake-model` | `E2E_REAL_API_KEY` / `E2E_REAL_MODEL` |
| tests run | all (filter with `--grep`) | only `@real` |

Each lane is a Playwright project, and only the chosen one exists: `--project=real` (or
`E2E_LANE=real`, an alias) picks the real lane, anything else is the fake lane. So a bare run never
reaches the paid lane, and the real project's own `@real` filter holds under any `--grep` (Playwright
ANDs the two). The real lane refuses to start when a `requires` variable is unset.

### Fake model
OpenAI `/v1/chat/completions` + `/v1/models`, Anthropic `/v1/messages`, streaming and not, tool
calls. Answer order: `[[stub:NAME]]` → `<scripts>/NAME.json` (single, or `{"turns":[…]}`); first
matching `rules` entry (`{match, reply | tool_call}`; Python-style `(?P<name>…)`, a leading
`(?i)`, `$1` / `\1` / `\g<name>` in `reply` are accepted so one rules file serves any engine); the `responder` process (JSON lines: one
request per line on stdin, one `{"reply":…}|{"tool_calls":…}|null` per line on stdout — any
language); else `ok`. Every request is recorded (`calls()`).

## Events and results — the product contract (schema v1)

Written to `<out>/events.jsonl` while the run goes, and POSTed (JSON, one event per request, in
order) to `E2E_EVENTS_URL` when set, with `Authorization: Bearer $E2E_EVENTS_TOKEN` when that is
set. A POST is tried 3 times with backoff; delivery never fails the run. Every event carries
`v`, `run_id`, `seq` (1, 2, … within the run; dedupe and order by it), `event_id` (a uuid) and `at`:

    run.started    project, lane, total, git:{sha,branch} (null outside a repo), engine_version,
                   playwright_version, workers, shard, trigger ($E2E_TRIGGER, default "manual")
    test.started   test_id, case_id, title, tags, retry, worker
    test.finished  test_id, case_id, title, tags, retry, final (no attempt follows), duration_ms,
                   status: passed|failed|timedOut|interrupted|skipped (this attempt), error, artifacts
    run.finished   status: passed|failed|interrupted|timedout, counts, errors, duration_ms

`run.finished` is always the last event and is sent only after `results.json` is on disk. A
consumer treats a run that has sent no event for N minutes (longer than the slowest test) and no
`run.finished` as aborted.

`<out>/results.json`, written atomically (temp file + rename):

    {"v":1,
     "run": {run_id, project, lane, status, started_at, finished_at, duration_ms,
             counts:{passed,failed,flaky,skipped,not_run}, errors:[…]},
     "tests": [{test_id, case_id, title, file (spec, relative to the config), tags, status: passed|failed|flaky|skipped|not_run,
                retries, duration_ms, error, artifacts:[paths relative to <out>]}],
     "coverage": {written, covered, missing:{<priority>:[case ids]}, unknown_cases:[…],
                  untagged_tests:[titles]}}

`not_run` = the run ended (interrupted, max failures, timeout) before the test started; `skipped`
= the test skipped itself. `errors` = errors outside any test (a spec that does not load, a worker
fixture's teardown, `afterAll`). `unknown_cases` = case ids a test names that no CSV row has.
Coverage counts the tests selected for this run (a `--grep` narrows it).

Also `results.csv` (one row per test) and `summary.md` (run status, counts, failures one line
each, errors outside tests, coverage). `<out>` = `E2E_OUT` or `<config dir>/.out/<run id>`.

**Nothing secret leaves the process.** Before any event, result or summary is written or sent,
the value of every env var whose name looks like a credential (`*KEY*`, `*TOKEN*`, `*SECRET*`,
`*PASSWORD*`, `E2E_REAL_*`) becomes `«redacted»`, and error text is capped at 4 kB (the full text
stays in the trace and `error-context.md` under `artifacts/`).
