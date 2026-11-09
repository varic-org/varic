// Workflows on a local project that need no database: run from the list, a condition that says
// why, a run that asks for an input, a run parked at a Human gate.
import { expect } from 'e2e-engine'
import type { Page } from '@playwright/test'
import { addStep, apply, definition, openBuilder, test } from './helpers/workflows'

type Api = Parameters<typeof definition>[0]
type App = Parameters<typeof definition>[1]

async function condition(page: Page, field: string, comparison: string, value: string) {
  await page.getByRole('textbox', { name: 'Condition field' }).fill(field)
  await page.getByRole('combobox', { name: 'Condition comparison' }).selectOption(comparison)
  await page.getByRole('textbox', { name: 'Condition value' }).fill(value)
  await apply(page)
}

async function saveDraftAndList(page: Page) {
  await page.getByRole('button', { name: 'Close' }).click()
  await page.getByRole('button', { name: 'Save draft' }).click()
  await expect(page.getByText('Saved draft ✓')).toBeVisible({ timeout: 15_000 })
  await page.getByRole('button', { name: '← Workflows' }).click()
}

async function runs(api: Api, app: App, name: string): Promise<any[]> {
  const pid = app.state.project_id
  const wfs = await definition(api, app, name)
  expect(wfs).toHaveLength(1)
  return (await api('GET', `/api/agent/workflow/runs/?project_id=${pid}&definition_id=${wfs[0].id}`))
    .json
}

/** The newest run of `name` once it is no longer running (≤30 s). */
async function finishedRun(page: Page, api: Api, app: App, name: string) {
  let rows: any[] = []
  for (let i = 0; i < 150; i++) {
    // ▶ Run in the builder saves the workflow first: it may not be stored yet.
    rows = (await definition(api, app, name)).length ? await runs(api, app, name) : []
    if (rows.length && rows[0].status !== 'running') return rows[0]
    await page.waitForTimeout(200)
  }
  throw new Error(`no finished run of ${name}: ${JSON.stringify(rows)}`)
}

test.describe('Workflows runs', () => {
  // No case id: WORKFLOWS-WF-RUN-FROM-LIST-001 is a cloud project's database query; this is the
  // same flow on a local project with an Only if… step.
  test(
    'A saved draft run with ▶ Run from the list asks first; its run reads Succeeded in the drawer and the builder',
    { tag: ['@smoke'] },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('listrun')
      await openBuilder(page, goto, api, app, later, name, 'Manually')
      await apply(page)
      await addStep(page, 'Only if…')
      await condition(page, 'statuz', 'is', 'paid')
      await saveDraftAndList(page)

      await page.getByRole('button', { name: `Run ${name}` }).click()
      const ask = page.getByRole('dialog', { name: `Run ${name}` })
      await expect(ask).toContainText(`Run "${name}"?`)
      await expect(ask).toContainText('There is no dry run.')
      await ask.getByRole('button', { name: '▶ Run now' }).click()
      await expect(page.getByText('JUMP TO A RUN')).toBeVisible({ timeout: 15_000 })
      // The drawer can show before the run is listed (a loaded CI box): wait for the row.
      await expect.poll(async () => (await runs(api, app, name)).length, { timeout: 15_000 }).toBe(1)
      const all = await runs(api, app, name)
      const num = `#${all[0].id}`
      await expect(page.getByText(num, { exact: true })).toBeVisible()
      await expect(page.getByText(new RegExp(`· ${num} ·`))).toBeVisible({ timeout: 15_000 })

      await page.getByText('open ↗').click()
      await expect(page.getByText(`Run ${num}`, { exact: true })).toBeVisible({ timeout: 15_000 })
      await expect(page.getByText(/^PAST RUNS · 1$/)).toBeVisible()
      await expect(page.getByRole('button', { name: 'Only if…' })).toBeVisible()
      const run = await finishedRun(page, api, app, name)
      expect(run.status, JSON.stringify(run)).toBe('done')
      await expect(page.getByText('Succeeded', { exact: true }).first()).toBeVisible()
      await expect(page.getByText('⎇ no')).toBeVisible()
    },
  )

  test(
    'An "Only if…" with no field to compare fails the run at that step with the reason',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-CONDITION-SAYS-WHY-001' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('nofield')
      await openBuilder(page, goto, api, app, later, name, 'Manually')
      await apply(page)
      await addStep(page, 'Only if…')
      await page.getByRole('button', { name: 'Close' }).click()
      await page.getByRole('button', { name: '▶ Run' }).click()

      const why =
        "a condition needs a `field` to compare — a binding, or a dot path into this node's input."
      await expect(page.getByText('✕ Run failed at Only if…')).toBeVisible({ timeout: 30_000 })
      await expect(page.getByText('Failed', { exact: true }).first()).toBeVisible()
      await expect(page.getByText(why, { exact: true })).toBeVisible()
      await expect(page.getByText('Succeeded', { exact: true })).toHaveCount(1)
      expect((await finishedRun(page, api, app, name)).status).toBe('failed')
    },
  )

  test(
    'A field not on the input is compared as a literal and the log says so; the skipped yes branch names the check that ended it',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-CONDITION-SAYS-WHY-003' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('literal')
      await openBuilder(page, goto, api, app, later, name, 'Manually')
      await apply(page)
      await addStep(page, 'Only if…')
      await condition(page, 'statuz', 'is', 'paid')
      await page.getByRole('button', { name: 'Add a step on yes' }).click()
      await page
        .getByRole('listbox', { name: 'Step palette' })
        .getByRole('option', { name: 'Transform', exact: true })
        .click()
      await page.getByRole('combobox', { name: 'Transform operation' }).selectOption('Count them')
      await apply(page)
      await page.getByRole('button', { name: 'Close' }).click()
      await page.getByRole('button', { name: '▶ Run' }).click()

      await expect(page.getByText('Run #').first()).toBeVisible({ timeout: 30_000 })
      await expect(page.getByText('Skipped', { exact: true })).toBeVisible({ timeout: 30_000 })
      await expect(page.getByText('⎇ no')).toBeVisible()
      await expect(page.getByText('✕ Run failed at')).toHaveCount(0)
      const literal = "(compared as a literal — 'statuz' is not a field on this node's input)"
      await page.getByRole('button', { name: 'Only if…' }).click()
      const log = page.getByRole('region', { name: 'Step log' })
      await expect(log).toContainText(literal, { timeout: 15_000 })
      await page.getByRole('button', { name: 'Transform', exact: true }).click()
      await expect(log).toContainText('skipped — not reached', { timeout: 15_000 })
      await expect(log).toContainText("`n2` selected 'no', so the edge labelled 'yes'")
      await expect(log).toContainText(literal)
      await expect(log).not.toContainText('an earlier step failed')
      expect((await finishedRun(page, api, app, name)).status).toBe('done')
    },
  )

  test(
    'A trigger that asks for "Order id" (a number): ▶ Run validates it and the value reaches the run',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-RUN-ASKS-FOR-INPUTS-002' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('inputs')
      await openBuilder(page, goto, api, app, later, name, 'Manually')
      await page.getByRole('button', { name: '＋ Add an input' }).click()
      await page.getByRole('textbox', { name: 'Input name' }).fill('order_id')
      await page.getByRole('textbox', { name: 'Input label' }).fill('Order id')
      await page.getByRole('combobox', { name: 'Input kind' }).selectOption('number')
      await apply(page)
      await addStep(page, 'Only if…')
      await condition(page, 'order_id', 'is more than', '5000')
      await saveDraftAndList(page)

      await page.getByRole('button', { name: `Run ${name}` }).click()
      const ask = page.getByRole('dialog', { name: `Run ${name}` })
      await expect(ask).toContainText(`Run "${name}"?`)
      const order = ask.getByRole('textbox', { name: 'Order id' })
      const run = ask.getByRole('button', { name: '▶ Run', exact: true })
      await expect(ask.getByText('Order id is required.')).toBeVisible({ timeout: 15_000 })
      await expect(run).toBeDisabled()
      await order.fill('abc')
      await expect(ask.getByText('Order id must be a number.')).toBeVisible()
      await expect(run).toBeDisabled()
      await order.fill('5003')
      await expect(run).toBeEnabled()
      await run.click()
      await expect(page.getByText('JUMP TO A RUN')).toBeVisible({ timeout: 15_000 })
      const row = await finishedRun(page, api, app, name)
      await expect.poll(async () => (await runs(api, app, name)).length, { timeout: 15_000 }).toBe(1)
      expect(row.status, JSON.stringify(row)).toBe('done')
      await expect(page.getByText('Succeeded', { exact: true }).first()).toBeVisible({
        timeout: 30_000,
      })
      expect(row.trigger_payload.order_id, JSON.stringify(row)).toBe(5003)
    },
  )

  test(
    'A run parked at a Human gate offers Approve and Reject, not Stop; Reject ends it',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-WF-STOP-A-RUNNING-RUN-001' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('parked')
      await openBuilder(page, goto, api, app, later, name, 'Manually')
      await apply(page)
      await addStep(page, 'Human gate')
      await saveDraftAndList(page)

      await page.getByRole('button', { name: `Run ${name}` }).click()
      await page
        .getByRole('dialog', { name: `Run ${name}` })
        .getByRole('button', { name: '▶ Run now' })
        .click()
      await expect(page.getByText('JUMP TO A RUN')).toBeVisible({ timeout: 15_000 })
      await expect(page.getByRole('button', { name: `Run ${name}` })).toBeDisabled({
        timeout: 15_000,
      })
      await page.getByText('open ↗').click()

      await expect(page.getByText('AWAITING APPROVAL · 1 item')).toBeVisible({ timeout: 30_000 })
      await expect(page.getByText('Waiting', { exact: true }).first()).toBeVisible()
      await expect(page.getByRole('button', { name: /^✓ Approve/ })).toBeVisible()
      const reject = page.getByRole('button', { name: '✕ Reject' })
      await expect(reject).toBeVisible()
      await expect(page.getByRole('button', { name: 'Stop run' })).toHaveCount(0)
      expect((await runs(api, app, name))[0].status).toBe('awaiting_approval')

      await reject.click()
      await expect(page.getByText('AWAITING APPROVAL · 1 item')).toHaveCount(0, {
        timeout: 30_000,
      })
      await expect(page.getByRole('button', { name: /^✓ Approve/ })).toHaveCount(0)
      expect(['awaiting_approval', 'running', 'done']).not.toContain(
        (await runs(api, app, name))[0].status,
      )
    },
  )

  test(
    'A new Transform step shows "Remove duplicates" (Applied) and the run runs that operation',
    {
      tag: ['@regression'],
      annotation: { type: 'case', description: 'WORKFLOWS-BUG-TRANSFORM-SHOWN-OP-NOT-SAVED' },
    },
    async ({ page, goto, api, app, unique, later }) => {
      const name = unique('dedupe')
      await openBuilder(page, goto, api, app, later, name, 'Manually')
      await apply(page)
      await addStep(page, 'Transform')
      await expect(page.getByRole('combobox', { name: 'Transform operation' })).toHaveValue('dedupe')
      await expect(page.getByRole('button', { name: 'Applied' })).toBeDisabled()
      await page.getByRole('button', { name: 'Close' }).click()
      await page.getByRole('button', { name: '▶ Run' }).click()
      const run = await finishedRun(page, api, app, name)
      const [wf] = await definition(api, app, name)
      expect(wf.nodes[1].config.cfg.op, 'the saved step holds what the inspector showed').toBe(
        'dedupe',
      )
      // A Manual trigger hands the step no list, so the run ends there — but on dedupe's own
      // check, never on a missing operation.
      expect(run.reason, JSON.stringify(run)).toContain('transform `dedupe` needs a list')
      expect(run.reason).not.toContain('is not one of')
    },
  )
})
