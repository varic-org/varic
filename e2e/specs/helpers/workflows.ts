import { expect } from 'e2e-engine'
import type { Page } from '@playwright/test'

export { test, escape } from './agents'

type Goto = (path: string) => Promise<unknown>
type Api = (method: string, path: string, body?: unknown) => Promise<{ json: any }>
type App = { baseURL: string; state: Record<string, any> }
type Later = (fn: () => Promise<unknown>) => void

export async function definition(api: Api, app: App, name: string): Promise<any[]> {
  const pid = app.state.project_id
  const defs = (await api('GET', `/api/agent/workflow/definitions/?project_id=${pid}`)).json
  return defs.filter((d: any) => d.name === name)
}

export async function deleteWorkflow(page: Page, api: Api, app: App, name: string) {
  const pid = app.state.project_id
  const cookies = await page.context().cookies()
  const csrf = cookies.find((c) => c.name === 'csrftoken')!.value
  for (const wf of await definition(api, app, name)) {
    const resp = await page
      .context()
      .request.delete(
        `${app.baseURL}/api/agent/workflow/definitions/${wf.id}/?project_id=${pid}`,
        { headers: { 'X-CSRFToken': csrf, Referer: app.baseURL } },
      )
    expect(resp.ok(), `delete ${name}: ${resp.status()} ${await resp.text()}`).toBe(true)
  }
}

/** Workflows → Create → name it → pick the trigger (not applied yet); deleted after the test. */
export async function openBuilder(
  page: Page,
  goto: Goto,
  api: Api,
  app: App,
  later: Later,
  name: string,
  trigger: string,
) {
  await goto('/devtools?tab=workflows')
  // The empty list (still loading) offers a second Create button; either starts one.
  await page.getByRole('button', { name: '＋ Create workflow' }).first().click()
  const title = page.getByRole('textbox', { name: 'Workflow name' })
  await expect(title).toHaveValue('Untitled workflow', { timeout: 15_000 })
  await title.fill(name)
  later(() => deleteWorkflow(page, api, app, name))
  await page.getByText('Pick a trigger').click()
  await page.getByRole('combobox', { name: 'Run when' }).selectOption(trigger)
}

export async function apply(page: Page) {
  await page.getByRole('button', { name: 'Apply changes' }).click()
  await expect(page.getByRole('button', { name: 'Applied' })).toBeDisabled()
}

/** A step after the trigger (the only step toolbar while the trigger is selected). */
export async function addStep(page: Page, option: string) {
  await page.getByRole('button', { name: 'Add a step after this one' }).click()
  await page
    .getByRole('listbox', { name: 'Step palette' })
    .getByRole('option', { name: option, exact: true })
    .click()
}
