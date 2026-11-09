// Workspace and account settings, and the workspace switcher, on the app's own backend.
import type { Page } from '@playwright/test'
import { test, expect } from 'e2e-engine'
import { type Goto, cleanups, escape } from './helpers/settings'

const OWNER_EMAIL = 'local@desktop.invalid'
const later = cleanups()

/** Top bar → Workspace and account settings → the section whose name starts `section`. */
async function openSettings(page: Page, goto: Goto, section: string) {
  await goto('/devtools?tab=chat')
  await page.getByRole('button', { name: 'Workspace and account settings' }).click()
  await page
    .getByRole('navigation', { name: 'Settings sections' })
    .getByRole('button', { name: new RegExp('^' + escape(section) + ' ') })
    .click()
  await expect(page.getByRole('heading', { level: 2, name: section })).toBeVisible({
    timeout: 15_000,
  })
}

async function workspaceName(page: Page, goto: Goto) {
  await openSettings(page, goto, 'Workspace')
  const name = page.getByRole('textbox', { name: 'Name' })
  await expect(name).not.toHaveValue('', { timeout: 15_000 })
  return name.inputValue()
}

/** The top bar's workspace button and, after a press, its menu. */
async function switcher(page: Page, name: string) {
  await page.getByRole('button', { name, exact: true }).click()
  const menu = page.getByRole('menu', { name })
  await expect(menu).toBeVisible()
  return menu
}

test.describe('WorkspaceSettings', () => {
  test('Account details', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSPACE-ACCOUNT-DETAILS-001' },
  }, async ({ page, goto }) => {
    // Account's Sign-in card shows the owner's email with no "This address hasn't been
    // confirmed yet." line; "Workspaces · 1" lists the owner's workspace marked Current.
    const name = await workspaceName(page, goto)
    await openSettings(page, goto, 'Account')
    await expect(page.getByText('Sign-in', { exact: true })).toBeVisible()
    await expect(page.getByRole('code').filter({ hasText: OWNER_EMAIL }).last()).toBeVisible()
    await expect(page.getByText("This address hasn't been confirmed yet.")).toHaveCount(0)
    await expect(page.getByText('Workspaces · 1', { exact: true })).toBeVisible()
    const rows = page.getByRole('list', { name: 'Workspaces' }).getByRole('listitem')
    await expect(rows).toHaveCount(1)
    await expect(rows.first()).toContainText(name)
    await expect(rows.first().getByText('Current', { exact: true })).toBeVisible()
  })

  test('Rename the workspace', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSPACE-RENAME-001' },
  }, async ({ page, goto, unique }) => {
    // Renaming the workspace shows "Saved." by the button; the settings rail's workspace group
    // takes the new name; the URL slug is unchanged and described as "Fixed"; the switcher
    // names the new name as the current workspace.
    const old = await workspaceName(page, goto)
    const slug = await page.getByRole('code').filter({ hasText: /^ws-/ }).last().innerText()
    const next = `Team ${unique('ws')}`

    later(async () => {
      await openSettings(page, goto, 'Workspace')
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
    const rail = page.getByRole('navigation', { name: 'Settings sections' })
    await expect(rail.getByText(next, { exact: true })).toBeVisible()
    await expect(rail.getByText(old, { exact: true })).toHaveCount(0)
    await expect(page.getByRole('code').filter({ hasText: slug }).last()).toBeVisible()
    await expect(page.getByText(/^Fixed\. /)).toBeVisible()

    await goto('/devtools?tab=chat')
    const menu = await switcher(page, next)
    await expect(
      menu.getByRole('menuitemradio', { name: next, exact: true, checked: true }),
    ).toBeVisible()
    await expect(menu.getByRole('menuitemradio', { name: old, exact: true })).toHaveCount(0)
  })

  test('The switcher names workspaces only', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSPACE-SWITCHER-NAMES-ONLY-001' },
  }, async ({ page, goto }) => {
    // On the workspace page, inside the project and after a reload, the switcher's Workspaces
    // group holds the one owner's workspace and ends "Signed in as <owner>"; no "This computer"
    // row, no Local/Cloud badge in it, and no Create/Join a workspace item.
    const name = await workspaceName(page, goto)
    for (const where of ['workspace', 'project', 'reloaded workspace']) {
      await goto('/devtools?tab=chat')
      if (where !== 'project') {
        await page.getByRole('button', { name: 'Workspace home' }).click()
        await expect(page.getByRole('heading', { level: 2, name: 'Projects' })).toBeVisible()
      }
      if (where.startsWith('reloaded')) await page.reload()
      const menu = await switcher(page, name)
      await expect(menu.getByText('Workspaces', { exact: true })).toBeVisible()
      await expect(menu.getByRole('menuitemradio')).toHaveCount(1)
      await expect(menu.getByRole('menuitem')).toHaveCount(0)
      await expect(
        menu.getByRole('menuitemradio', { name, exact: true, checked: true }),
      ).toBeVisible()
      await expect(menu.getByText(`Signed in as ${OWNER_EMAIL}`, { exact: true })).toBeVisible()
      for (const absent of ['This computer', 'Local', 'Cloud', 'Create a workspace'])
        await expect(menu.getByText(absent, { exact: true })).toHaveCount(0)
      await expect(menu.getByText('Join a workspace', { exact: true })).toHaveCount(0)
      await page.keyboard.press('Escape')
      await expect(menu).toHaveCount(0)
    }
  })
})
