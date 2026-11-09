import { test, expect } from 'e2e-engine'

test('home page greets', { tag: ['@p0', '@smoke', '@real'], annotation: { type: 'case', description: 'SITE-001' } }, async ({ page, goto, app }) => {
  await goto('/')
  await expect(page.getByRole('heading', { name: 'Hello site' })).toBeVisible()
  expect(app.state.greeting).toBe('hi')
})

test('the boot gets the fake model', { annotation: { type: 'case', description: 'SITE-002' } }, async ({ api, fakeModel, unique }) => {
  const res = await api('GET', '/api/model')
  expect(res.json.url).toBe(fakeModel.url)
  const r = await fetch(fakeModel.url + '/chat/completions', { method: 'POST', body: JSON.stringify({ messages: [{ role: 'user', content: 'hi' }] }) })
  expect((await r.json()).choices[0].message.content).toBe('ok')
  expect(fakeModel.calls().length).toBe(1)
  expect(unique('x')).toMatch(/^x-[0-9a-f]{8}$/)
})
