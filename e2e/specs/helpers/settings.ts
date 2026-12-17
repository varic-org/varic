import type { Page } from '@playwright/test'
import { test, expect } from 'e2e-engine'

export type Goto = (path: string) => Promise<unknown>
export type Unique = (prefix: string) => string

export const escape = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')

/** A cleanup stack for the tests of the file (or describe) it is called in: functions run last
 * first after each test, pass or fail, and any that cannot restore fails the test. */
export function cleanups() {
  let fns: Array<() => Promise<unknown>> = []
  test.afterEach(async () => {
    const run = fns.reverse()
    fns = []
    const errors: unknown[] = []
    for (const fn of run) {
      try {
        await fn()
      } catch (e) {
        errors.push(e)
      }
    }
    if (errors.length) throw errors[0]
  })
  return (fn: () => Promise<unknown>) => {
    fns.push(fn)
  }
}

export type Later = ReturnType<typeof cleanups>

// Project settings → Environment

export const MASK = '••••••••'

export const envName = (unique: Unique, prefix: string) =>
  unique(prefix).replace(/-/g, '_').toUpperCase()

export async function openEnv(page: Page, goto: Goto) {
  await goto('/devtools?tab=settings&section=environment')
  await expect(page.getByRole('heading', { level: 2, name: 'Environment variables' })).toBeVisible({
    timeout: 15_000,
  })
  await expect(page.getByText(/values hidden$|^No environment variables yet/)).toBeVisible({
    timeout: 15_000,
  })
}

export async function addOne(page: Page, name: string, value: string) {
  await page.getByRole('textbox', { name: 'Variable name' }).fill(name)
  await page.getByRole('textbox', { name: 'Variable value' }).fill(value)
  await page.getByRole('button', { name: 'Add', exact: true }).click()
}

export const listed = (page: Page, name: string) =>
  page
    .getByRole('listitem')
    .filter({ has: page.getByRole('button', { name: `Remove ${name}`, exact: true }) })

/** Whatever the test leaves set is removed again, so every test starts with none. */
export function removeEnvLater(later: Later, page: Page, goto: Goto, ...names: string[]) {
  later(async () => {
    await openEnv(page, goto)
    for (const name of names) {
      const button = page.getByRole('button', { name: `Remove ${name}`, exact: true })
      if (await button.count()) {
        await button.click()
        await expect(button).toHaveCount(0, { timeout: 15_000 })
      }
    }
  })
}

// Project settings panes that store one choice

export const sections = (page: Page) => page.getByRole('navigation', { name: 'Project settings' })

/** The section-list entry whose name starts with `label` (its caption follows). */
export const section = (page: Page, label: string) =>
  sections(page).getByRole('button', { name: new RegExp('^' + escape(label)) })

export async function openSection(page: Page, goto: Goto, label: string, heading?: string) {
  await goto('/devtools?tab=settings')
  await section(page, label).click()
  await expect(page.getByRole('heading', { level: 2, name: heading ?? label })).toBeVisible({
    timeout: 15_000,
  })
}

export async function save(page: Page) {
  await page.getByRole('button', { name: 'Save', exact: true }).click()
  await expect(page.getByText('Saved ✓', { exact: true })).toBeVisible({ timeout: 15_000 })
}

/** Pick the radio whose name starts with `radio`. The cards ignore clicks until the saved
 * choice has loaded, which is when one of them reads checked. */
export async function pick(page: Page, group: string, radio: string) {
  const choices = page.getByRole('radiogroup', { name: group })
  await expect(choices.getByRole('radio', { checked: true })).toHaveCount(1, { timeout: 15_000 })
  await choices.getByRole('radio', { name: new RegExp('^' + escape(radio)) }).check()
}

/** Cleanup: pick `radio` in `group` on section `label` again, save if that changed anything,
 * and wait until the section's caption reads it. */
export function pickLater(
  later: Later,
  page: Page,
  goto: Goto,
  label: string,
  group: string,
  radio: string,
) {
  later(async () => {
    await openSection(page, goto, label)
    await pick(page, group, radio)
    if (await page.getByText('unsaved changes', { exact: true }).isVisible()) await save(page)
    await expect(section(page, label)).toHaveAccessibleName(`${label} ${radio}`, {
      timeout: 10_000,
    })
  })
}
