import { spawnSync } from 'node:child_process'
import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, join, resolve } from 'node:path'
import { parseArgs } from 'node:util'
import { aiCommand, AIError, triage, writeCases } from './ai.ts'
import { buildReport, type StepFile, writeStep } from './aiReport.ts'
import { loadCatalog } from './cases.ts'
import type { E2EUse } from './config.ts'
import { FakeModel } from './fakeModel.ts'
import { fixFailures } from './fixer.ts'
import { init, InitError } from './init.ts'
import { LLM, llmConfig } from './llm.ts'
import { writeSpecs } from './writer.ts'

const USAGE = `usage:
  e2e-engine init --dir DIR (--url URL [--boot CMD] | --boot CMD --ready REGEX)
  e2e-engine write-cases --config FILE [--base REF] [--head REF]
  e2e-engine triage --out DIR [--config FILE]
  e2e-engine write --config FILE --ai-out DIR [--base REF] [--head REF|WORKTREE]
  e2e-engine fix --config FILE --failed DIR --ai-out DIR [--base REF] [--head REF|WORKTREE]
  e2e-engine report --ai-out DIR [--failed DIR]
  e2e-engine fake-model [--port N] [--scripts DIR] [--rules FILE] [--responder CMD]`

const words = (s?: string) => (s ? s.split(/\s+/).filter(Boolean) : undefined)

const repoRoot = (dir: string) =>
  spawnSync('git', ['rev-parse', '--show-toplevel'], { cwd: dir, encoding: 'utf8' }).stdout.trim() || dir

/** Run one AI step and record it (result, model use, or why the AI was unavailable) in
 * `<ai-out>/<name>.json`; an unreachable model never fails the command. */
async function step<T>(dir: string, name: string, body: (llm: LLM) => Promise<T>): Promise<void> {
  mkdirSync(dir, { recursive: true })
  let llm: LLM | undefined
  let rec: StepFile<T>
  try {
    llm = new LLM(llmConfig())
    rec = { ok: true, result: await body(llm) }
  } catch (e) {
    rec = { ok: false, error: e instanceof Error ? e.message : String(e) }
  }
  if (llm) rec.model = { model: llm.model, calls: llm.calls, ms: llm.ms }
  writeStep(join(dir, `${name}.json`), rec)
  console.log(`${name}: ${rec.ok ? 'done' : rec.error}`)
}

function loadConfig(file: string): { root: string; e2e: E2EUse } {
  const path = resolve(file)
  const mod = require(path)
  const cfg = mod.default ?? mod
  const e2e = cfg.use?.e2e as E2EUse | undefined
  if (!e2e) throw new Error(`${file} is not a defineE2EConfig config`)
  return { root: dirname(path), e2e }
}

async function main(argv: string[]): Promise<number> {
  const [cmd, ...rest] = argv
  const { values: v } = parseArgs({
    args: rest,
    options: {
      dir: { type: 'string' },
      url: { type: 'string' },
      boot: { type: 'string' },
      ready: { type: 'string' },
      config: { type: 'string' },
      base: { type: 'string' },
      head: { type: 'string' },
      out: { type: 'string' },
      port: { type: 'string' },
      scripts: { type: 'string' },
      rules: { type: 'string' },
      responder: { type: 'string' },
      'ai-out': { type: 'string' },
      failed: { type: 'string' },
    },
  })
  if (cmd === 'init') {
    if (!v.dir) throw new InitError('--dir is required')
    for (const p of init({ dir: v.dir, url: v.url, boot: words(v.boot), ready: v.ready })) console.log(p)
    return 0
  }
  if (cmd === 'write-cases') {
    if (!v.config) throw new AIError('--config is required')
    const { root, e2e } = loadConfig(v.config)
    const out = writeCases({
      root,
      specs: resolve(root, e2e.testDir ?? './specs'),
      drafts: resolve(root, e2e.drafts ?? './drafts'),
      catalog: loadCatalog(e2e.cases, root),
      command: aiCommand(e2e.ai?.command),
      base: v.base,
      head: v.head,
    })
    console.log(out)
    return 0
  }
  if (cmd === 'triage') {
    if (!v.out) throw new AIError('--out is required')
    const configured = v.config ? loadConfig(v.config).e2e.ai?.command : undefined
    console.log(triage(resolve(v.out), () => aiCommand(configured)))
    return 0
  }
  if (cmd === 'write' || cmd === 'fix') {
    if (!v.config || !v['ai-out']) throw new AIError('--config and --ai-out are required')
    const configPath = resolve(v.config)
    const { root, e2e } = loadConfig(configPath)
    const aiOut = resolve(v['ai-out'])
    const common = { root: repoRoot(root), configPath, base: v.base ?? 'origin/main', head: v.head ?? 'HEAD', out: aiOut }
    if (cmd === 'write') {
      await step(aiOut, 'write', (llm) =>
        writeSpecs({
          ...common,
          llm,
          specsDir: resolve(root, e2e.testDir ?? './specs'),
          casesDir: e2e.cases ? dirname(resolve(root, e2e.cases)) : undefined,
          catalog: loadCatalog(e2e.cases, root),
          paths: e2e.ai?.paths,
          context: e2e.ai?.context,
        }),
      )
    } else {
      if (!v.failed) throw new AIError('--failed is required')
      await step(aiOut, 'fix', (llm) => fixFailures({ ...common, llm, paths: e2e.ai?.paths, failedOut: resolve(v.failed!) }))
    }
    return 0
  }
  if (cmd === 'report') {
    if (!v['ai-out']) throw new AIError('--ai-out is required')
    const dir = resolve(v['ai-out'])
    const { report, md } = buildReport(dir, v.failed ? resolve(v.failed) : undefined)
    writeFileSync(join(dir, 'ai-report.json'), JSON.stringify(report, null, 2) + '\n')
    writeFileSync(join(dir, 'ai-report.md'), md)
    console.log(md)
    return report.red ? 1 : 0
  }
  if (cmd === 'fake-model') {
    const fm = await new FakeModel({
      port: Number(v.port ?? 0),
      scripts: v.scripts,
      rules: v.rules,
      responder: words(v.responder),
    }).start()
    console.log(`fake model on ${fm.url}`)
    await new Promise<void>((r) => process.once('SIGINT', r).once('SIGTERM', r))
    await fm.stop()
    return 0
  }
  console.error(USAGE)
  return 2
}

main(process.argv.slice(2)).then(
  (code) => process.exit(code),
  (e) => {
    console.error(`e2e-engine: ${e instanceof Error ? e.message : e}`)
    process.exit(1)
  },
)
