// Integrations → Sources: an MCP server saved, turned off, and still off after the app reloads.
//
// No server answers at the saved address: the row reads "Saved — no check for this one", which
// is all a turned-off source needs.
import type { Page } from '@playwright/test'
import { test, expect } from 'e2e-engine'
import { type Goto, cleanups, escape } from './helpers/settings'

const OFF = "Turned off — settings kept, steps can't use it"
const later = cleanups()

const sources = (page: Page) => page.getByRole('region', { name: 'Sources' })
const row = (page: Page, name: string) =>
  sources(page).getByRole('group', { name, exact: true })
const actions = (page: Page, name: string) =>
  row(page, name).getByRole('button', { name: `${name} actions`, exact: true })

async function openIntegrations(page: Page, goto: Goto) {
  await goto('/devtools?tab=integrations')
  await expect(sources(page).getByRole('heading', { name: 'Sources' })).toBeVisible({
    timeout: 15_000,
  })
  await expect(sources(page).getByRole('button', { name: 'Add MCP server' })).toBeVisible({
    timeout: 15_000,
  })
}

async function addMcpServer(page: Page, goto: Goto, name: string, address: string) {
  await sources(page).getByRole('button', { name: 'Add MCP server' }).click()
  const dialog = page.getByRole('dialog', { name: 'Add MCP server' })
  await dialog.getByRole('textbox', { name: 'Name', exact: true }).fill(name)
  await dialog.getByRole('textbox', { name: 'Address' }).fill(address)
  await dialog.getByRole('button', { name: 'Save' }).click()
  await expect(dialog).toHaveCount(0, { timeout: 15_000 })
  await expect(actions(page, name)).toBeVisible({ timeout: 15_000 })
  // Cleanup for a saved source: Remove it, confirmed.
  later(async () => {
    await openIntegrations(page, goto)
    await expect(actions(page, name)).toBeVisible({ timeout: 15_000 })
    await actions(page, name).click()
    await page.getByRole('menuitem', { name: 'Remove' }).click()
    await sources(page).getByRole('button', { name: `Remove ${name}`, exact: true }).click()
    await expect(actions(page, name)).toHaveCount(0, { timeout: 15_000 })
  })
}

test.describe('Integrations', () => {
  test('A turned-off source stays off after a relaunch', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'INTEGRATIONS-INT-TURN-OFF-SURVIVES-RELAUNCH-002' },
  }, async ({ page, goto, unique }) => {
    // A saved MCP server turned off says so in a toast ("<name> is turned off. Its settings are
    // kept; steps can't use it."), and after the app reloads its row is still under Sources
    // reading "Turned off — settings kept, steps can't use it" with Turn on; the Remove confirm
    // offers "Remove <name>" and Cancel, no "Turn off instead", and Cancel leaves the row as it
    // was. (The reload stands in for quitting the desktop app.)
    const name = `relaunch logs ${unique('mcp')}`
    const src = row(page, name)
    await openIntegrations(page, goto)
    await addMcpServer(page, goto, name, 'http://127.0.0.1:9/mcp')
    await expect(src.getByText(`${name} · 127.0.0.1:9`, { exact: true })).toBeVisible()
    await expect(src).toHaveAccessibleDescription('Saved — no check for this one')

    await actions(page, name).click()
    const menu = page.getByRole('menu', { name: `${name} actions` })
    await expect(menu.getByRole('menuitem')).toHaveText(['Replace', 'Turn off', 'Remove'])
    await menu.getByRole('menuitem', { name: 'Turn off' }).click()
    await expect(
      page.getByText(`${name} is turned off. Its settings are kept; steps can't use it.`),
    ).toBeVisible({ timeout: 15_000 })
    await expect(src).toHaveAccessibleDescription(OFF)

    await page.reload()
    await expect(actions(page, name)).toBeVisible({ timeout: 15_000 })
    await expect(src).toHaveAccessibleDescription(OFF)
    await expect(src.getByRole('button', { name: 'Turn on', exact: true })).toBeVisible()

    await actions(page, name).click()
    await page.getByRole('menuitem', { name: 'Remove' }).click()
    await expect(src.getByText(new RegExp('^' + escape(`Remove ${name}?`)))).toBeVisible()
    await expect(src.getByRole('button', { name: `Remove ${name}`, exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Turn off instead' })).toHaveCount(0)
    await src.getByRole('button', { name: 'Cancel' }).click()
    await expect(src.getByRole('button', { name: `Remove ${name}`, exact: true })).toHaveCount(0)
    await expect(src).toHaveAccessibleDescription(OFF)
    await expect(src.getByRole('button', { name: 'Turn on', exact: true })).toBeVisible()
  })
})
