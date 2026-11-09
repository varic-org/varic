import type { Adapter } from 'e2e-engine'
import { SEEN_CHECKLIST, VARIC_BRIDGE } from './bridge.ts'

/** Every test's browser is the desktop app's window on the booted instance: signed in, the
 * preload bridge stubbed (`window.varic`), the setup checklist seen. */
const adapter: Adapter = {
  async newContext(browser, app) {
    const ctx = await browser.newContext({ baseURL: app.baseURL, viewport: { width: 1440, height: 900 } })
    const cookies = Object.entries(app.state.cookies as Record<string, string>)
    await ctx.addCookies(cookies.map(([name, value]) => ({ name, value, url: app.baseURL })))
    await ctx.addInitScript(VARIC_BRIDGE)
    await ctx.addInitScript(SEEN_CHECKLIST)
    return ctx
  },

  /** Every page of the app is a project's: the booted project's id rides along. */
  url(app, path) {
    if (path.includes('project_id=') || !path.startsWith('/devtools')) return app.baseURL + path
    return `${app.baseURL}${path}${path.includes('?') ? '&' : '?'}project_id=${app.state.project_id}`
  },
}

export default adapter
