// Project settings → Environment: add, paste, refuse and remove the variables setup uses.
import { test, expect } from 'e2e-engine'
import {
  MASK,
  addOne,
  cleanups,
  envName,
  listed,
  openEnv,
  removeEnvLater,
} from './helpers/settings'

const later = cleanups()

test.describe('SettingsEnv', () => {
  test('Environment variables: add, paste, remove', {
    tag: ['@smoke'],
    annotation: { type: 'case', description: 'SETTINGS-ENVIRONMENT-VARIABLES-001' },
  }, async ({ page, goto, unique }) => {
    // Add lists a variable masked under "Currently set" ("1 variable · values hidden"); pasting
    // API_URL + PORT warns PORT won't be applied, and Save stores API_URL only; after removing
    // the first only API_URL remains and the section reads "1 set".
    const greeting = envName(unique, 'GREETING')
    const apiUrl = envName(unique, 'API_URL')
    removeEnvLater(later, page, goto, greeting, apiUrl, 'PORT')
    await openEnv(page, goto)
    await expect(page.getByText('No environment variables yet.')).toBeVisible()

    await addOne(page, greeting, 'hello-secret')
    await expect(listed(page, greeting)).toBeVisible({ timeout: 15_000 })
    await expect(listed(page, greeting).getByText(MASK)).toHaveCount(1)
    await expect(page.getByText('1 variable · values hidden', { exact: true })).toBeVisible()

    await page
      .getByRole('textbox', { name: 'Add or update variables' })
      .fill(`${apiUrl}=http://localhost:9\nPORT=3000`)
    const warning = page.getByRole('status').filter({ hasText: 'Reserved names are managed by varic' })
    await expect(warning).toContainText('PORT')
    await expect(warning).toContainText('won’t be applied')
    await expect(page.getByText('unsaved changes', { exact: true })).toBeVisible()
    await page.getByRole('button', { name: 'Save', exact: true }).click()
    await expect(listed(page, apiUrl)).toBeVisible({ timeout: 15_000 })
    await expect(listed(page, 'PORT')).toHaveCount(0)
    await expect(page.getByText('2 variables · values hidden', { exact: true })).toBeVisible()
    for (const secret of ['hello-secret', 'http://localhost:9'])
      await expect(page.getByText(secret)).toHaveCount(0)

    await page.getByRole('button', { name: `Remove ${greeting}`, exact: true }).click()
    await expect(listed(page, greeting)).toHaveCount(0, { timeout: 15_000 })
    await expect(listed(page, apiUrl)).toBeVisible()
    await expect(page.getByText('1 variable · values hidden', { exact: true })).toBeVisible()
    await expect(
      page
        .getByRole('navigation', { name: 'Project settings' })
        .getByRole('button', { name: 'Environment 1 set' }),
    ).toBeVisible()
  })

  test('Refused names are never listed', {
    tag: ['@smoke'],
    annotation: { type: 'case', description: 'SETTINGS-ENV-REFUSED-NAMES-001' },
  }, async ({ page, goto, unique }) => {
    // A varic secret (ANTHROPIC_API_KEY) and a malformed name ("MY VAR") are refused with a red
    // alert and never listed; "MY VAR=1" pasted disables Save; pasting a good name beside
    // ANTHROPIC_API_KEY warns it won't be applied and saves only the good one, masked.
    const good = envName(unique, 'REFUSED_OK')
    removeEnvLater(later, page, goto, good, 'ANTHROPIC_API_KEY')
    await openEnv(page, goto)
    const save = page.getByRole('button', { name: 'Save', exact: true })

    await addOne(page, 'ANTHROPIC_API_KEY', 'sk-ant-e2e')
    await expect(
      page
        .getByRole('alert')
        .filter({ hasText: "Env var 'ANTHROPIC_API_KEY': reserved (a varic secret)." }),
    ).toBeVisible({ timeout: 15_000 })
    await expect(listed(page, 'ANTHROPIC_API_KEY')).toHaveCount(0)

    await addOne(page, 'MY VAR', '1')
    await expect(
      page
        .getByRole('alert')
        .filter({ hasText: "Env var 'MY VAR': not a valid environment variable name." }),
    ).toBeVisible({ timeout: 15_000 })
    await expect(listed(page, 'MY VAR')).toHaveCount(0)

    const paste = page.getByRole('textbox', { name: 'Add or update variables' })
    await paste.fill('MY VAR=1')
    await expect(
      page
        .getByRole('alert')
        .filter({ hasText: /"MY VAR" isn.t a valid name — use letters, numbers and/ }),
    ).toBeVisible()
    await expect(save).toBeDisabled()

    await paste.fill(`${good}=fine\nANTHROPIC_API_KEY=sk-ant-e2e`)
    const warning = page.getByRole('status').filter({ hasText: 'Reserved names are managed by varic' })
    await expect(warning).toContainText('ANTHROPIC_API_KEY')
    await expect(save).toBeEnabled()
    await save.click()
    await expect(listed(page, good)).toBeVisible({ timeout: 15_000 })
    await expect(listed(page, good).getByText(MASK)).toHaveCount(1)
    await expect(listed(page, 'ANTHROPIC_API_KEY')).toHaveCount(0)
    await expect(page.getByText('1 variable · values hidden', { exact: true })).toBeVisible()
  })
})
