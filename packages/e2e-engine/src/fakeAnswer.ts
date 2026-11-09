import { readFileSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import type { Responder } from './responder.ts'

/** What the fake model answers, in order:
 * 1. `[[stub:NAME]]` in the user's prompt plays `<scripts>/NAME.json`;
 * 2. the first `rules` entry whose `match` regex hits the prompt;
 * 3. the responder process;
 * 4. `ok`.
 * A script, rule or responder answer has one shape (Answer), or `{turns: [Answer, …]}`: turn n
 * answers after n assistant replies to the prompt; past the last turn the answer is `ok`.
 * A rule's `reply` is its text with `$1` / `$<name>` (or Python-style `\1` / `\g<name>`) filled. */

export interface ToolCall {
  name: string
  arguments?: unknown
}

export interface Answer {
  text?: string
  tool_calls?: ToolCall[]
  delay_s?: number
  chunks?: number | null
  status?: number
  error?: string
  turns?: Answer[]
}

export interface Rule extends Answer {
  match: string
  reply?: string
  tool_call?: ToolCall
}

export type Wire = 'openai' | 'anthropic'

export class AnswerError extends Error {}

const STUB = /\[\[stub:([\w.-]+)\]\]/
const DEFAULT: Answer = { text: 'ok' }

type Message = { role?: string; content?: unknown }

function text(content: unknown): string {
  if (typeof content === 'string') return content
  if (!Array.isArray(content)) return ''
  return content
    .filter((b) => b && typeof b === 'object' && [undefined, 'text', 'input_text'].includes(b.type))
    .map((b) => String(b.text ?? ''))
    .join(' ')
}

/** [index, text] of the last user message that has words (not only tool results). */
export function lastPrompt(messages: Message[]): [number, string] {
  for (let i = messages.length - 1; i >= 0; i--) {
    const m = messages[i]
    if (m.role === 'user' && text(m.content).trim()) return [i, text(m.content)]
  }
  return [messages.length, '']
}

function turn(answer: Answer, n: number): Answer {
  const turns = answer.turns ?? [answer]
  return n < turns.length ? turns[n] : DEFAULT
}

function readJson<T>(path: string, what: string): T {
  try {
    return JSON.parse(readFileSync(path, 'utf8')) as T
  } catch (e) {
    throw new AnswerError(`fake model: bad ${what} ${path}: ${(e as Error).message}`)
  }
}

function expand(template: string, m: RegExpExecArray): string {
  return template.replace(/\\g<(\w+)>|\$<(\w+)>|\\(\d+)|\$(\d+)/g, (_, g1, g2, n1, n2) => {
    const name = g1 ?? g2
    if (name !== undefined) return /^\d+$/.test(name) ? (m[+name] ?? '') : (m.groups?.[name] ?? '')
    return m[Number(n1 ?? n2)] ?? ''
  })
}

/** Python-style `(?P<name>…)` groups and a leading `(?i)` are accepted, so one rules file
 * serves any engine. */
export function compile(pattern: string): RegExp {
  const flags = pattern.startsWith('(?i)') ? 'i' : ''
  return new RegExp(pattern.replace(/^\(\?i\)/, '').replace(/\(\?P</g, '(?<'), flags)
}

export function fromRules(rules: Rule[], prompt: string): Answer | null {
  for (const rule of rules) {
    const m = compile(rule.match).exec(prompt)
    if (!m) continue
    const { match: _m, reply, tool_call, ...answer } = rule
    const out: Answer = { ...answer }
    if (reply !== undefined) out.text = expand(reply, m)
    if (tool_call) {
      out.tool_calls = [tool_call]
      out.text ??= ''
    }
    return out
  }
  return null
}

export interface AnswerSources {
  scripts?: string
  rules?: string
  responder?: Responder
}

export async function answer(
  body: Record<string, any>,
  wire: Wire,
  path: string,
  src: AnswerSources,
): Promise<Answer> {
  const messages: Message[] = body.messages ?? []
  const [at, prompt] = lastPrompt(messages)
  const n = messages.slice(at + 1).filter((m) => m.role === 'assistant').length
  const stub = STUB.exec(prompt)
  if (stub) {
    const file = join(src.scripts ?? '.', `${stub[1]}.json`)
    if (!existsSync(file)) throw new AnswerError(`fake model: no script '${stub[1]}' (${file})`)
    return turn(readJson<Answer>(file, 'script'), n)
  }
  if (src.rules) {
    const hit = fromRules(readJson<Rule[]>(src.rules, 'rules file'), prompt)
    if (hit) return turn(hit, n)
  }
  if (src.responder) {
    let got: Answer | null
    try {
      got = await src.responder.ask({ wire, path, body })
    } catch (e) {
      throw new AnswerError(`fake model: responder failed: ${(e as Error).message}`)
    }
    if (got) return got
  }
  return DEFAULT
}
