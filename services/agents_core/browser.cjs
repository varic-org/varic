// The browser runs inside the same container as the harness, over a private stdio pipe.
const { chromium } = require('playwright')
const readline = require('node:readline')
const { randomUUID } = require('node:crypto')
const { join } = require('node:path')
const { mkdirSync } = require('node:fs')

const workspace = process.argv[2]
const proxy = process.env.HTTPS_PROXY
const env = { HOME: '/tmp/home', PATH: process.env.PATH }
const errors = []
const downloads = new Set()
let browser
let context
let page

function record(message) {
  errors.push(message.slice(0, 1000))
  if (errors.length > 30) errors.shift()
}

function webUrl(value) {
  const url = new URL(value)
  if (!['https:', 'http:'].includes(url.protocol) || url.hostname === 'varic-proxy') {
    throw new Error('Use an HTTP or HTTPS page URL.')
  }
  return url.href
}

async function start() {
  mkdirSync(workspace, { recursive: true })
  browser = await chromium.launch({
    env, timeout: 10_000, downloadsPath: workspace, proxy: proxy ? { server: proxy } : undefined,
  })
  context = await browser.newContext({ acceptDownloads: true, serviceWorkers: 'block' })
  await context.route('**/*', route => {
    try {
      webUrl(route.request().url())
    } catch {
      return route.abort()
    }
    return route.continue()
  })
  page = await context.newPage()
  page.setDefaultTimeout(10_000)
  page.on('console', msg => { if (msg.type() === 'error') record(msg.text()) })
  page.on('pageerror', err => record(err.message))
  page.on('download', download => {
    const name = download.suggestedFilename().replace(/[^\w.-]/g, '_').slice(-120)
    const path = join(workspace, `download-${randomUUID()}-${name}`)
    const saving = download.saveAs(path).catch(err => record(err.message))
    downloads.add(saving)
    void saving.finally(() => downloads.delete(saving))
  })
}

const locator = ({ selector }) => {
  if (typeof selector !== 'string' || !selector) throw new Error('Provide a Playwright selector.')
  return page.locator(selector)
}

const actions = {
  async open({ url }) {
    await page.goto(webUrl(url), { waitUntil: 'domcontentloaded' })
    return page.url()
  },
  async snapshot() {
    return (await page.locator('body').ariaSnapshot()).slice(0, 32_000)
  },
  async click(input) {
    await locator(input).click()
    return 'Clicked.'
  },
  async type(input) {
    await locator(input).fill(input.text)
    return 'Entered text.'
  },
  async press(input) {
    if (input.selector) await locator(input).press(input.key)
    else await page.keyboard.press(input.key)
    return 'Pressed key.'
  },
  async wait_for_text({ text }) {
    if (typeof text !== 'string' || !text) throw new Error('Provide text to wait for.')
    await page.getByText(text, { exact: true }).first().waitFor({ state: 'visible' })
    return 'Text is visible.'
  },
  async screenshot() {
    const path = join(workspace, `screenshot-${randomUUID()}.png`)
    await page.screenshot({ path })
    return path
  },
  async console_errors() {
    return errors.join('\n') || 'No console errors.'
  },
}

async function run() {
  let startup
  try {
    for await (const line of readline.createInterface({ input: process.stdin })) {
      try {
        const request = JSON.parse(line)
        if (request.close) break
        const input = request.input
        if (!Object.hasOwn(actions, input.action)) throw new Error('Unknown browser action.')
        startup ??= start().catch(async error => {
          startup = undefined  // the next action launches again
          try { await context?.close() } catch {}
          try { await browser?.close() } catch {}
          browser = context = page = undefined
          throw error
        })
        await startup
        const text = await actions[input.action](input)
        process.stdout.write(JSON.stringify({ text }) + '\n')
      } catch (error) {
        process.stdout.write(JSON.stringify({ error: error.message.slice(0, 500) }) + '\n')
      }
    }
  } finally {
    process.stdin.destroy()
    let timer
    try {
      await Promise.race([
        Promise.allSettled(downloads),
        new Promise(resolve => { timer = setTimeout(resolve, 750) }),
      ])
    } finally {
      clearTimeout(timer)
      try { await context?.close() } finally { await browser?.close() }
    }
  }
}

run().catch(error => {
  console.error(error.message)
  process.exitCode = 1
})
