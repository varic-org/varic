// Workspace rail: moving between pages never blanks the window.
import { test, expect } from 'e2e-engine'

test.describe('WorkspaceTabs', () => {
  test('Workspace tabs never blank the window', {
    tag: ['@regression'],
    annotation: { type: 'case', description: 'WORKSPACE-TABS-NO-BLANK-001' },
  }, async ({ page, goto }) => {
    // Through Agents, Skills, Integrations, Settings, Projects and Skills again, every look shows
    // the top bar and the workspace rail, and the page left, the new one or a loading skeleton
    // — never an empty content area; the second Skills open shows its list at once.
    const marks: Record<string, ReturnType<typeof page.getByRole>> = {
      Projects: page.getByRole('heading', { level: 2, name: 'Projects' }),
      Agents: page.getByRole('button', { name: 'New agent' }),
      Skills: page.getByRole('button', { name: '+ New' }),
      Integrations: page.getByRole('region', { name: 'Sources' }),
      Settings: page.getByRole('heading', { level: 2, name: 'AI providers' }),
    }
    const loading = page.getByRole('status', { name: 'Loading', exact: true })
    const chromeDrawn = async () =>
      (await page.getByRole('button', { name: 'Workspace home' }).isVisible()) &&
      (await page.getByRole('navigation', { name: 'Workspace', exact: true }).isVisible())

    await goto('/devtools?tab=chat')
    await page.getByRole('button', { name: 'Workspace home' }).click()
    const rail = page.getByRole('navigation', { name: 'Workspace', exact: true })
    await rail.getByRole('button', { name: 'Projects', exact: true }).click()
    await expect(marks.Projects).toBeVisible({ timeout: 15_000 })
    let here = 'Projects'
    for (const to of ['Agents', 'Skills', 'Integrations', 'Settings', 'Projects', 'Skills']) {
      const seenSkills = to === 'Skills' && here !== 'Agents'
      await rail.getByRole('button', { name: to, exact: true }).click()
      const deadline = Date.now() + 1_500
      while (Date.now() < deadline) {
        expect(await chromeDrawn(), `PRODUCT BUG: top bar or rail gone going ${here} → ${to}`).toBe(
          true,
        )
        // One query, so one look at the page: three separate isVisible calls straddle the
        // skeleton → page swap and can each miss what is drawn.
        const drawn = await marks[here].or(marks[to]).or(loading).first().isVisible()
        expect(
          drawn,
          `PRODUCT BUG: empty content area going ${here} → ${to} (neither page drawn, no skeleton)`,
        ).toBe(true)
        if (await marks[to].isVisible()) break
        await new Promise((r) => setTimeout(r, 50))
      }
      await expect(marks[to]).toBeVisible({ timeout: seenSkills ? 1_000 : 15_000 })
      here = to
    }
  })
})
