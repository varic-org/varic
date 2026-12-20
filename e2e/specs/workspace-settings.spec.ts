// A personal workspace's General settings and the workspace switcher, on the app's own backend.
import type { Page } from '@playwright/test'
import { test, expect } from 'e2e-engine'
import { type Goto, cleanups, escape } from './helpers/settings'

const OWNER_EMAIL = 'local@desktop.invalid'
const later = cleanups()

/** Rail → Settings → General: where the workspace runs, and its name. */
async function openGeneral(page: Page, goto: Goto) {
  await goto('/devtools?tab=chat')
  await page.getByRole('button', { name: 'Workspace home' }).click()
  await page.getByRole('navigation', { name: 'Workspace' }).getByRole('button', { name: 'Settings' }).click()
  await sections(page).getByRole('button', { name: 'General' }).click()
  await expect(page.getByRole('heading', { level: 2, name: 'General' })).toBeVisible({
    timeout: 15_000,
  })
}
const sections = (page: Page) => page.getByRole('navigation', { name: 'Workspace settings' })

async function workspaceName(page: Page, goto: Goto) {
  await openGeneral(page, goto)
  const name = page.getByRole('textbox', { name: 'Name' })
  await expect(name).not.toHaveValue('', { timeout: 15_000 })
  return name.inputValue()
}

/** The top bar's workspace button says the name and the kind. */
const trigger = (name: string) => `${name}, Local. Switch workspace`

/** The top bar's workspace button and, after a press, its menu. */
async function switcher(page: Page, name: string) {
  await page.getByRole('button', { name: trigger(name), exact: true }).click()
  const menu = page.getByRole('menu', { name: trigger(name) })
  await expect(menu).toBeVisible()
  return menu
}

test.describe('WorkspaceSettings', () => {
  test('A personal workspace has no team and no account', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSPACE-PERSONAL-NO-TEAM-001' },
  }, async ({ page, goto }) => {
    // Neither rail offers "Teams & account" or "Workers"; Settings › General says the workspace
    // runs on this computer, and no section names members, an email or a sign-in.
    await goto('/devtools?tab=chat')
    for (const rail of ['Project', 'Workspace']) {
      const nav = page.getByRole('navigation', { name: rail, exact: true })
      await expect(nav.getByRole('button', { name: 'Settings' })).toBeVisible({ timeout: 15_000 })
      for (const absent of ['Teams & account', 'Workers'])
        await expect(nav.getByRole('button', { name: absent })).toHaveCount(0)
      if (rail === 'Project') await page.getByRole('button', { name: 'Workspace home' }).click()
    }
    await openGeneral(page, goto)
    await expect(page.getByText('Where it runs', { exact: true })).toBeVisible()
    await expect(page.getByText('Local · this computer', { exact: true })).toBeVisible()
    await expect(sections(page).getByRole('button')).toHaveCount(6)
    for (const absent of [/member/i, /invit/i, /Sign-in/, new RegExp(escape(OWNER_EMAIL))])
      await expect(page.getByText(absent)).toHaveCount(0)
  })

  test('Rename the workspace', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSPACE-RENAME-001' },
  }, async ({ page, goto, unique }) => {
    // Renaming the workspace in Settings › General shows "Saved." by the button; the top bar
    // and its menu take the new name at once, and both keep it after a reload.
    const old = await workspaceName(page, goto)
    const next = `Side ${unique('ws')}`

    later(async () => {
      await openGeneral(page, goto)
      const box = page.getByRole('textbox', { name: 'Name' })
      await expect(box).not.toHaveValue('', { timeout: 15_000 })
      if ((await box.inputValue()) !== old) {
        await box.fill(old)
        await page.getByRole('button', { name: 'Save changes' }).click()
        await expect(page.getByText('Saved.', { exact: true })).toBeVisible({ timeout: 15_000 })
      }
    })
    await page.getByRole('textbox', { name: 'Name' }).fill(next)
    await page.getByRole('button', { name: 'Save changes' }).click()
    await expect(page.getByText('Saved.', { exact: true })).toBeVisible({ timeout: 15_000 })
    await expect(page.getByRole('button', { name: trigger(old), exact: true })).toHaveCount(0)

    for (const look of ['at once', 'reloaded']) {
      if (look === 'reloaded') await page.reload()
      const menu = await switcher(page, next)
      await expect(
        menu.getByRole('menuitemradio', { name: next, exact: true, checked: true }),
      ).toBeVisible()
      await expect(menu.getByRole('menuitemradio', { name: old, exact: true })).toHaveCount(0)
      await page.keyboard.press('Escape')
    }
    expect(await workspaceName(page, goto)).toBe(next)
  })

  test('The switcher says Local on its button and on the group, never on a row', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSPACE-SWITCHER-NAMES-ONLY-001' },
  }, async ({ page, goto }) => {
    // On the workspace home (AI Chat), inside the project and after a reload, the switcher's button
    // reads "<name>, Local"; its "Local · this computer" group holds the one workspace, "Cloud"
    // offers "Set up or join…" (never signed in), then "New workspace…"; no "Signed in as".
    const name = await workspaceName(page, goto)
    for (const where of ['workspace', 'project', 'reloaded workspace']) {
      await goto('/devtools?tab=chat')
      if (where !== 'project') {
        await page.getByRole('button', { name: 'Workspace home' }).click()
        await expect(page).toHaveURL(/\/devtools$/)
        await expect(page.getByRole('log', { name: 'Conversation transcript' })).toBeVisible()
      }
      if (where.startsWith('reloaded')) await page.reload()
      const menu = await switcher(page, name)
      await expect(menu.getByRole('group', { name: 'Local · this computer' })).toBeVisible()
      await expect(menu.getByRole('group', { name: 'Cloud', exact: true })).toBeVisible()
      await expect(menu.getByRole('menuitemradio')).toHaveCount(1)
      await expect(menu.getByRole('menuitem')).toHaveText(['Set up or join…', 'New workspace…'])
      await expect(
        menu.getByRole('menuitemradio', { name, exact: true, checked: true }),
      ).toBeVisible()
      for (const absent of ['Join a team…', 'Create a workspace', 'Join a workspace'])
        await expect(menu.getByText(absent, { exact: true })).toHaveCount(0)
      await expect(menu.getByText(/^Signed in as/)).toHaveCount(0)
      await page.keyboard.press('Escape')
      await expect(menu).toHaveCount(0)
    }
  })
})
