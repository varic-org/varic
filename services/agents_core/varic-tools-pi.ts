// Varic's own tools (Slack, GitHub) for Pi (an extension): each call goes to VARIC_TOOLS_URL (the turn's proxy), and
// Varic runs it with its own token. Copied into the chat home beside the tool list; loaded with `-e`.
import { readFileSync } from 'fs'
import { dirname, join } from 'path'
import { fileURLToPath } from 'url'
import { Type } from 'typebox'

const here = typeof __dirname === 'string' ? __dirname : dirname(fileURLToPath(import.meta.url))
const tools = JSON.parse(readFileSync(join(here, 'varic-tools.json'), 'utf8'))

export default function (pi: any) {
  for (const t of tools) {
    pi.registerTool({
      name: t.name, label: t.name, description: t.description, promptSnippet: t.description,
      parameters: Type.Unsafe(t.input_schema),
      async execute(_id: string, input: any) {
        const body: any = { tool: t.name, input }
        let d: any
        do { // {wait: id}: the person has not answered yet; ask again
          const r = await fetch(process.env.VARIC_TOOLS_URL as string, {
            method: 'POST', headers: { 'content-type': 'application/json' },
            body: JSON.stringify(body), signal: AbortSignal.timeout(300e3),
          })
          d = await r.json()
          body.wait = d.wait
        } while (d.wait)
        if (d.error) throw new Error(d.error)
        return { content: [{ type: 'text', text: d.text }, ...(d.images || []).map(({ data, mimeType }: { data: string; mimeType: string }) =>
          ({ type: 'image', data, mimeType }))], details: undefined }
      },
    })
  }
}
