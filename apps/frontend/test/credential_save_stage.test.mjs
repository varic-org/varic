// A save that got further than the failure must not be reported as a failed save.
//
// The original defect (#586, then its twin in #590) lived in the projects-list
// credentials modal: one press ran seal → optional GitHub PUT → status re-read under a
// single catch that blamed the first leg for all three, so a credential already on disk
// was reported as "Couldn't save it — try again".
//
// THAT MODAL IS GONE (credential consolidation Step 6b — the GitHub token and the Claude
// credential have one record and one screen, and the projects list is not it). The
// PROPERTY it protected is not gone, and it moved with the surface: Integrations' identity
// save is a two-leg press — write the connection, then ask the vendor whether the secret
// works — and the second leg failing must never claim the first one did. This file follows
// it there. The stage-copy table (`saveFailureText`) went with the three-leg chain it
// described; two legs need two sentences, and both are inline in the component.
//
// EVALUATED, NOT MATCHED. The branch is lifted out of the real .tsx, type-stripped and
// RUN against stubs — so this fails if the check stops being optional, if the catch starts
// covering both legs, or if a failed check starts reporting a failed save. A regex over the
// file would do none of that.
//
// Run: npm test -w apps/frontend

import { test } from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'
import { createRequire } from 'node:module'
import { loadDir } from '../test-support/ts_dir.mjs'

const here = dirname(fileURLToPath(import.meta.url))
const { transformSync } = createRequire(import.meta.url)('esbuild')

const read = (rel) => readFileSync(join(here, rel), 'utf8')

/** The real leaf, executed — the seed below hands the lifted branch the SAME `savedNote`
 *  the app calls, so a change to its wording fails here rather than shipping. */
const outDir = mkdtempSync(join(tmpdir(), 'credential-save-stage-'))
const loadTs = async (rel, name) => {
  const file = join(outDir, name)
  writeFileSync(file, transformSync(read(rel), { loader: 'ts', format: 'esm' }).code)
  return import(file)
}
// THE DIRECTORY, not one file — see `test-support/ts_dir.mjs`. `savedNote` lives in
// `credentialState/verdict.ts` now and the barrel is what the app imports.
const CRED_DIR = join(here, '../src/pages/DevToolsPage/IntegrationsTab/credentialState')
const CS = await loadDir(CRED_DIR)

/** The source between `opener`'s `{` and its matching `}`, type-stripped. */
const blockAfter = (src, opener) => {
  const at = src.indexOf(opener)
  assert.notEqual(at, -1, `could not find the branch: ${opener}`)
  let i = src.indexOf('{', at + opener.length - 1)
  assert.notEqual(i, -1, `no block opens at: ${opener}`)
  const start = i
  let depth = 0
  for (; i < src.length; i++) {
    if (src[i] === '{') depth++
    else if (src[i] === '}' && --depth === 0) break
  }
  const body = src.slice(start + 1, i)
  // Type-stripped INSIDE a function wrapper, then unwrapped. A bare body containing a
  // top-level `return` — which every extracted `function` has — is rejected by esbuild as
  // module syntax; wrapping is what makes an extracted function body as liftable as an
  // extracted arrow body.
  const code = transformSync(`async function __lifted() {${body}}`, { loader: 'ts' }).code
  return code.slice(code.indexOf('{') + 1, code.lastIndexOf('}'))
}

/** Run a source fragment with `ctx` as its scope; unknown names become recording stubs. */
const run = (fragment, seed, calls) => {
  const ctx = new Proxy({ ...seed }, {
    has: () => true,
    get: (t, k) => {
      if (typeof k === 'symbol') return undefined
      if (k in t) return t[k]
      return (...args) => { calls.push({ name: k, args }) }
    },
  })
  return new Function('ctx', `with (ctx) { ${fragment} }`)(ctx)
}

/** `with` routes EVERY identifier through the proxy, globals included — so a fragment that
 *  calls `String(x).trim()` gets a recording stub and a TypeError. Named here rather than
 *  guessed at per test. */
const GLOBALS = { String, Number, Boolean, Object, Array, JSON, Date, Promise, Error }

/** The same as `run`, for an `async` body: the fragment runs inside an async arrow so its
 *  `await`s are legal, and the caller gets the promise the press would have produced. */
const runAsync = (fragment, seed, calls) => {
  const ctx = new Proxy({ ...GLOBALS, ...seed }, {
    has: () => true,
    get: (t, k) => {
      if (typeof k === 'symbol') return undefined
      if (k in t) return t[k]
      return (...args) => { calls.push({ name: k, args }) }
    },
  })
  return new Function('ctx', `with (ctx) { return (async () => { ${fragment} })() }`)(ctx)
}

const TAB = read('../src/pages/DevToolsPage/IntegrationsTab/index.tsx')
const SAVE = blockAfter(TAB, 'const save = async (def: IdentitySlotDef, values: Record<string, string>) =>')

// THE TWO LEGS MOVED, THE PROPERTY DID NOT. The write-then-check pair used to be inline in
// the identity save; the browse dialog now writes credentials too, and one writer beats two
// (a catalog install that skipped the check would land every new connection in `unchecked`,
// the state this whole surface exists to stop being the normal one). So the legs are
// `install.ts` and are exercised there, while the SENTENCES a press produces — which is
// where #586 actually went wrong — stay on the component below.
const INSTALL = read('../src/pages/DevToolsPage/IntegrationsTab/install.ts')
const WRITE = blockAfter(INSTALL, 'export async function writeConnection(')

// The real GitHub slot's fields, both of them: the repo is the half that has to reach
// `Project.github_repo`, so a fixture carrying only the token could not see it go missing.
const DEF = {
  key: 'github', name: 'GitHub', vendor: 'GitHub', defaultName: 'GitHub',
  fields: [
    { key: 'repo', label: 'Default repo' },
    { key: 'token', label: 'Personal access token', secret: true },
  ],
}

/** The refusal type the writer throws when it will not even attempt the write. Declared at
 *  module scope in install.ts; seeded here so `instanceof` means the same thing on both
 *  sides of the lift. */
class WriteRefused extends Error {}

/** One call of the shared writer. `write` is whether the connection call lands; `check` is
 *  whether the vendor round-trip that follows it does; `rows` is what this project already
 *  has, which is what the duplicate guard reads. */
const writeConnection = async ({
  write, check, entry = DEF, existing = null, rows = [], canCheck = true,
  values = { token: 'ghp_secret', repo: 'acme/app' },
}) => {
  const calls = []
  const seed = {
    scope: 7,
    isWorkspaceScope: (s) => typeof s !== 'number',
    scopeParams: (s) => (typeof s === 'number' ? { project_id: s } : { workspace_id: s.workspaceId }),
    entry,
    name: 'GitHub',
    values,
    existing,
    WriteRefused,
    // The one-time install around the save is its own function (`sendInstalling`, below);
    // here the save is only the save.
    sendInstalling: (send) => send(),
    integrationOf: (e) => e.writes ?? e.key ?? e.id,
    // The RECORD leg. `Project.github_repo` is what the validate call and every run read;
    // the connection's `public_config.repo` is only a mirror of it.
    devtoolsService: {
      putCredentials: (id, body) => {
        calls.push({ name: 'putCredentials', args: [body, id] })
        return Promise.resolve({})
      },
    },
    connectionService: {
      list: (pid, integration) => {
        calls.push({ name: 'list', args: [pid, integration] })
        return Promise.resolve(rows)
      },
      create: (body) => {
        calls.push({ name: 'create', args: [body] })
        return write ? Promise.resolve({ id: 11, integration: 'github', can_check: canCheck }) : Promise.reject(new Error('502'))
      },
      update: (id, body) => {
        calls.push({ name: 'update', args: [body, id] })
        return write ? Promise.resolve({ id, integration: 'github', can_check: canCheck }) : Promise.reject(new Error('502'))
      },
      validate: (id) => {
        calls.push({ name: 'validate', args: [id] })
        return check ? Promise.resolve({ id, integration: 'github' }) : Promise.reject(new Error('500'))
      },
    },
  }
  // The calls ride the failure too: "it refused" is only half the property — "and it
  // refused before it wrote anything" is the other half.
  const result = await runAsync(WRITE, seed, calls).catch(e => { e.calls = calls; throw e })
  return { calls, result }
}

// The real mapping from a thrown thing to the sentence on screen, lifted rather than
// re-stated: a refusal is advice the user must act on, a failed call is "try again".
const FAILURE_TEXT = blockAfter(INSTALL, 'function failureText(e: unknown): string')
const failureText = (e) => run(FAILURE_TEXT, { e, WriteRefused, NOT_INSTALLED: 424 }, [])

/** One press of an identity card's Save, over a stubbed writer. `refuse` is the writer
 *  declining to attempt the write at all. */
const identitySave = async ({ write, check, refuse = null, state = 'unchecked' }) => {
  const calls = []
  const seed = {
    projectId: 7,
    scope: 7,
    def: DEF,
    values: { token: 'ghp_secret' },
    rowOf: () => null,
    CATALOG_BY_ID: { github: DEF },
    failureText,
    writeConnection: (...args) => {
      calls.push({ name: 'writeConnection', args })
      if (refuse) return Promise.reject(new WriteRefused(refuse))
      if (!write) return Promise.reject(new Error('502'))
      return Promise.resolve({
        saved: { id: 11, integration: 'github', name: 'GitHub' },
        checked: check ? { id: 11, integration: 'github', name: 'GitHub' } : null,
      })
    },
    stampsOf: () => ({ error: '', validatedAt: '2026-09-07T00:00:00Z' }),
    recordState: () => state,
    savedNote: CS.savedNote,
    statusLabel: () => 'Connected · checked just now',
    // ONE notice channel, as the tab has: the save branch raises a toast through `notify`
    // (`@varic/ui`'s `toaster`), and `announceRow` is the same channel for a row that was
    // checked. Both record under `notify` so the assertions read one stream, the way the
    // user sees one corner.
    notify: (text) => calls.push({ name: 'notify', args: [text] }),
    announceRow: (name, row) => calls.push({ name: 'notify', args: [`${name}: Connected`, row] }),
  }
  await runAsync(SAVE, seed, calls)
  return calls
}

const named = (calls, name) => calls.filter(c => c.name === name).map(c => c.args[0])

// ── the writer: two legs, and only one of them may sink the press ────────────────

test('the writer writes the connection and THEN asks the vendor about it', async () => {
  const { calls, result } = await writeConnection({ write: true, check: true })
  assert.deepEqual(calls.map(c => c.name), ['list', 'putCredentials', 'create', 'validate'],
    'the legs are gone, reordered, or one was dropped')
  assert.equal(result.checked.id, 11, 'the vendor’s verdict is not handed back to the caller')
})

// ── the repo the user typed has to reach the record the CHECK reads ──────────────
// `public_config.repo` is a mirror. `Project.github_repo` is the record, and it is what
// the validate call one line later measures — so writing only the mirror meant the check
// ran against the OLD repo and stamped the row invalid over a value just corrected.

test('a github save writes the repo to the RECORD, before the check that reads it', async () => {
  const { calls } = await writeConnection({ write: true, check: true })
  const put = calls.find(c => c.name === 'putCredentials')
  assert.ok(put, 'the repo was written only into the connection mirror, which no check reads')
  assert.deepEqual(put.args[0], { github_repo: 'acme/app' },
    'the record write did not carry the repo the user typed')
  assert.ok(calls.indexOf(put) < calls.findIndex(c => c.name === 'validate'),
    'the record is written after the check that reads it — the check still measures the old repo')
})

test('a repo left blank writes no record — blank means keep, here too', async () => {
  const { calls } = await writeConnection({
    write: true, check: true, existing: { id: 42 }, values: { token: 'ghp_secret' },
  })
  assert.equal(calls.filter(c => c.name === 'putCredentials').length, 0,
    'an untouched repo field cleared or rewrote the project record')
})

test('a non-github card never touches the github record', async () => {
  const entry = { id: 'gitlab', identity: true, name: 'GitLab', fields: [{ key: 'repo' }, { key: 'token', secret: true, label: 'Token' }] }
  const { calls } = await writeConnection({ write: true, check: true, entry })
  assert.equal(calls.filter(c => c.name === 'putCredentials').length, 0,
    'a GitLab repo was written into the project’s GitHub record')
})

// ── the two guards on the one unguarded writer ───────────────────────────────────

test('a CREATE with no secret is refused, not saved as a row the vendor rejects on sight', async () => {
  await assert.rejects(
    () => writeConnection({ write: true, check: true, values: { repo: 'acme/app' } }),
    (e) => {
      assert.ok(e instanceof WriteRefused, `a blank-secret create must be a typed refusal: ${e}`)
      assert.match(String(e.message), /[Pp]ersonal access token/,
        'the refusal does not name the field the user has to fill')
      return true
    },
  )
})

test('the refusal happens BEFORE anything is written', async () => {
  const calls = await writeConnection({ write: true, check: true, values: {} })
    .then(() => null, (e) => e.calls)
  assert.ok(calls, 'a secretless create was allowed through')
  assert.equal(calls.filter(c => c.name === 'create' || c.name === 'putCredentials').length, 0,
    `the refusal came after a write: ${JSON.stringify(calls.map(c => c.name))}`)
})

test('a blank secret on an UPDATE still means keep', async () => {
  const { calls } = await writeConnection({
    write: true, check: true, existing: { id: 42 }, values: { repo: 'acme/app' },
  })
  assert.ok(calls.some(c => c.name === 'update'),
    'the placeholder promises blank keeps the stored secret, and the update was refused instead')
})

test('a second row for an integration this project already has is refused, not minted', async () => {
  const entry = { ...DEF, id: 'github', identity: true, name: 'GitHub' }
  await assert.rejects(
    () => writeConnection({
      write: true, check: true, entry,
      rows: [{ id: 9, integration: 'github', name: 'GitHub' }],
    }),
    (e) => {
      assert.ok(e instanceof WriteRefused, 'a duplicate identity must be a typed refusal')
      assert.match(String(e.message), /already has/, `the refusal does not say why: ${e.message}`)
      return true
    },
  )
})

test('a duplicate is judged by NAME for a list-shaped connection — two databases are normal', async () => {
  const entry = {
    id: 'postgres', writes: 'database', name: 'Postgres', preset: { engine: 'postgres' },
    fields: [{ key: 'host' }, { key: 'password', secret: true, label: 'Password' }],
  }
  const rows = [{ id: 9, integration: 'database', name: 'analytics-db' }]
  const { calls } = await writeConnection({
    write: true, check: true, entry, rows, values: { host: 'db', password: 'hunter2' },
  })
  assert.ok(calls.some(c => c.name === 'create'), 'a second, differently named database was refused')

  await assert.rejects(
    () => writeConnection({
      write: true, check: true, entry, values: { host: 'db', password: 'hunter2' },
      rows: [{ id: 9, integration: 'database', name: 'GitHub' }],
    }),
    (e) => e instanceof WriteRefused,
    'a connection with a name this project already uses was minted beside it',
  )
})

test('an unreadable list does not block a save — it cannot prove a clash', async () => {
  const calls = []
  const seed = {
    projectId: 7, entry: DEF, name: 'GitHub', existing: null, WriteRefused,
    sendInstalling: (send) => send(),
    values: { token: 'ghp_secret' },
    integrationOf: (e) => e.writes ?? e.key ?? e.id,
    devtoolsService: { putCredentials: () => Promise.resolve({}) },
    connectionService: {
      list: () => Promise.reject(new Error('502')),
      create: (body) => { calls.push({ name: 'create', args: [body] }); return Promise.resolve({ id: 11, can_check: true }) },
      validate: (id) => { calls.push({ name: 'validate', args: [id] }); return Promise.resolve({ id }) },
    },
  }
  await runAsync(WRITE, seed, calls)
  assert.ok(calls.some(c => c.name === 'create'),
    'a failed read of the existing rows turned into a refusal to store the secret')
})

test('a failed CHECK returns "not checked", it does not throw over a stored secret', async () => {
  // The whole #586 shape, one layer down: the secret is on disk, so a throw here would
  // reach the caller's catch and be reported as a failed save.
  const { calls, result } = await writeConnection({ write: true, check: false })
  assert.ok(calls.some(c => c.name === 'create'), 'nothing was written')
  assert.equal(result.checked, null, 'a check that could not complete must be null, never a verdict')
  assert.ok(result.saved, 'the committed write was lost with the failed check')
})

test('a failed WRITE throws — the one ending the caller may blame the save for', async () => {
  await assert.rejects(() => writeConnection({ write: false, check: true }),
    'a write that never landed resolved as if it had')
})

test('an existing row is UPDATED, never re-created beside itself', async () => {
  const { calls } = await writeConnection({ write: true, check: true, existing: { id: 42 } })
  assert.deepEqual(calls.map(c => c.name), ['putCredentials', 'update', 'validate'])
  const update = calls.find(c => c.name === 'update')
  assert.equal(update.args[1], 42, 'the update was addressed to the wrong record')
})

test('secrets and public config are separated, and a preset cannot shadow a real field', async () => {
  const entry = {
    id: 'postgres', writes: 'database', preset: { engine: 'postgres' },
    fields: [{ key: 'host' }, { key: 'password', secret: true, label: 'Password' }],
  }
  const { calls } = await writeConnection({
    write: true, check: true, entry, values: { host: 'db', password: 'hunter2' },
  })
  const body = calls.find(c => c.name === 'create').args[0]
  assert.equal(body.integration, 'database', 'the card wrote its own id instead of the manifest’s')
  assert.equal(body.public_config.engine, 'postgres',
    'the preset was dropped — the shared database manifest would not know its driver')
  assert.ok(!('password' in body.public_config), 'a secret was written into public config')
})

// ── the press: which sentence a user is shown ────────────────────────────────────

test('the fixture is real: a clean press writes the connection and then checks it', async () => {
  const calls = await identitySave({ write: true, check: true })
  assert.ok(calls.some(c => c.name === 'writeConnection'), 'the save no longer writes a connection')
  const announced = named(calls, 'notify').filter(Boolean)
  assert.match(String(announced.pop()), /Connected/,
    'a save that was checked does not report what the vendor said')
})

test('a failed CHECK says the credential saved, and never claims the save failed', async () => {
  const calls = await identitySave({ write: true, check: false })
  const announced = named(calls, 'notify').filter(Boolean)
  const last = String(announced.pop() ?? '')
  assert.match(last, /saved/, `the write committed and nothing said so: ${JSON.stringify(announced)}`)
  assert.match(last, /not been checked/, `the user is not told the check is what failed: ${last}`)
  const blamed = calls.filter(c => c.name === 'setError' && /[Cc]ould not save/.test(String(c.args[1] ?? '')))
  assert.equal(blamed.length, 0,
    'the secret is stored and the screen sends the user back to store it again')
})

test('a committed write closes the form, even when the check that follows fails', async () => {
  const calls = await identitySave({ write: true, check: false })
  assert.ok(calls.some(c => c.name === 'setOpenSlot' && c.args[0] === null),
    'the form stays open over a saved credential, inviting a second save of the same secret')
})

test('a failed WRITE is the only ending that blames the save', async () => {
  const calls = await identitySave({ write: false, check: true })
  const blamed = calls.filter(c => c.name === 'setError' && /[Cc]ould not save/.test(String(c.args[1] ?? '')))
  assert.equal(blamed.length, 1, `nothing told the user the save failed: ${JSON.stringify(calls.map(c => c.name))}`)
  assert.match(String(blamed[0].args[1]), /[Nn]othing was changed/,
    'a failed write must say nothing changed — otherwise the user cannot tell it from a partial save')
  assert.equal(named(calls, 'notify').filter(Boolean).length, 0,
    'a failed write announced something as if it had worked')
})

test('a REFUSAL reaches the user as its own sentence, not as "try again"', async () => {
  const calls = await identitySave({ refuse: 'Personal access token is required. Paste it and save again.' })
  const shown = calls.filter(c => c.name === 'setError').map(c => String(c.args[1] ?? '')).filter(Boolean)
  assert.deepEqual(shown, ['Personal access token is required. Paste it and save again.'],
    `a refusal was flattened into the generic failure line: ${JSON.stringify(shown)}`)
})

test('a failed CALL still gets the retry sentence', () => {
  assert.match(failureText(new Error('502')), /try again/)
  assert.doesNotMatch(failureText(new WriteRefused('Paste it.')), /try again/,
    'the refusal was appended to, or replaced by, advice that cannot help')
})

test('the check is optional by construction, not by luck', () => {
  assert.match(WRITE, /connectionService\.validate\([^)]*\)[\s\S]{0,40}\.catch\(/,
    'the vendor check is no longer guarded by its own catch — one throw now loses the save')
})

// ── the loader: a list that failed is not a project with nothing in it ───────────
// `.catch(() => setConns([]))` rendered a failed load as "Nothing connected." — an empty
// screen inviting the user to add duplicates of rows that already exist, and identity
// buttons that quietly no-op because `rowOf` found nothing.

const LOAD = blockAfter(TAB, 'const load = useCallback(() =>')

const load = async ({ list }) => {
  const calls = []
  const seed = {
    projectId: 7,
    listRows: (scope, workspace, show) => (list ? Promise.resolve([{ id: 1 }]).then(show) : Promise.reject(new Error('502'))),
    devtoolsService: {
      getCredentialStatus: () => Promise.resolve({}),
      getProject: () => Promise.resolve({ review_identity: 'account' }),
    },
  }
  run(LOAD, seed, calls)
  await new Promise(r => setTimeout(r, 0))
  return calls
}

test('a list that could not be read is recorded as an ERROR, not as an empty project', async () => {
  const calls = await load({ list: false })
  const flagged = calls.filter(c => c.name === 'setLoadError').map(c => c.args[0])
  assert.deepEqual(flagged, [true],
    `the failed load left no error state, so the screen says "Nothing connected.": ${JSON.stringify(calls.map(c => c.name))}`)
})

test('a list that WAS read clears the error — a retry that works stops nagging', async () => {
  const calls = await load({ list: true })
  const flagged = calls.filter(c => c.name === 'setLoadError').map(c => c.args[0])
  assert.deepEqual(flagged, [false], 'a successful load leaves the failure banner up')
})

// ── the one connect list: every credential goes to the API ─────────────────────
// The backend keeps every project secret — hosted, and inside the desktop app alike — so a
// save is one call and never the shell (`components/ConnectProvider/target.ts`).

const TARGET = read('../src/components/ConnectProvider/target.ts')

test('a project’s key is one PUT: Claude’s as its key, every other provider’s under its id', () => {
  assert.match(TARGET, /id === 'anthropic' \? \{ anthropic_key: value \} : \{ provider_keys: \{ \[id\]: value \} \}/)
})

test('a Claude plan token is stored as one, on the project or the workspace', () => {
  assert.match(TARGET, /putCredentials\(projectId!, \{ claude_oauth_token: v \}\)/)
  assert.match(TARGET, /saveWorkspaceKey\(workspaceId!, 'subscription', v\)/)
})

test('the save lanes never reach for the shell: only a sign-in capture does', () => {
  const saves = TARGET.split('\n').filter(l => /save: \(/.test(l))
  assert.ok(saves.length >= 2)
  for (const line of saves) assert.equal(/window\.varic|shell/.test(line), false, line)
})

// ── the vendor is asked only where there is somebody to ask ──────────────────────

test('a connection nothing can check is NOT sent to a validate that would 400', async () => {
  // `can_check` is served by the plane that would have to make the call, and it is false for
  // ~20 of the 23 catalog integrations. The writer used to ask anyway: a round-trip spent to
  // be told 400, and then "It has not been checked yet" — a wait for a check that is never
  // coming. The row says `stored` instead, which is the truth.
  const { calls } = await writeConnection({ write: true, check: true, canCheck: false })
  assert.equal(calls.filter(c => c.name === 'validate').length, 0,
    'a row the backend says cannot be checked was sent to the check endpoint anyway')
  assert.ok(calls.some(c => c.name === 'create'), 'the secret was not stored')
})

test('a save that could not be checked says WHICH silence it is', async () => {
  // Two different silences, and telling somebody their Postgres password "has not been
  // checked yet" promises a check no version of this product is going to deliver.
  const checkable = await identitySave({ write: true, check: false, state: 'unchecked' })
  assert.match(String(named(checkable, 'notify').filter(Boolean).pop()),
    /not been checked yet/)
  const uncheckable = await identitySave({ write: true, check: false, state: 'stored' })
  assert.match(String(named(uncheckable, 'notify').filter(Boolean).pop()),
    /no check for this one/,
    'a credential nothing can ask about is announced as one somebody will get round to')
})
