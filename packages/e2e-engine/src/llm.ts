import { redact } from './secrets.ts'

/** The model the AI writer and fixer talk to: any server on either wire (OpenAI chat
 * completions or Anthropic messages), named by env so nothing vendor-specific is in a config:
 * E2E_AI_BASE_URL, E2E_AI_API_KEY, E2E_AI_MODEL, E2E_AI_WIRE (openai | anthropic, default
 * openai), E2E_AI_TIMEOUT_S, E2E_AI_MAX_TOKENS. Every prompt is redacted before it leaves the process. */

export class LLMError extends Error {}

export type Wire = 'openai' | 'anthropic'

export interface LLMConfig {
  baseURL: string
  apiKey: string
  model: string
  wire: Wire
  timeoutS: number
  maxTokens: number
}

export interface Msg {
  role: 'user' | 'assistant'
  content: string
}

export function llmConfig(env: NodeJS.ProcessEnv = process.env): LLMConfig {
  const missing = ['E2E_AI_BASE_URL', 'E2E_AI_MODEL'].filter((k) => !env[k])
  if (missing.length) throw new LLMError(`the AI helpers need ${missing.join(', ')} (and E2E_AI_API_KEY if the server wants one)`)
  const wire = (env.E2E_AI_WIRE || 'openai') as Wire
  if (wire !== 'openai' && wire !== 'anthropic') throw new LLMError(`E2E_AI_WIRE must be openai or anthropic, not ${wire}`)
  return {
    baseURL: env.E2E_AI_BASE_URL!.replace(/\/+$/, ''),
    apiKey: env.E2E_AI_API_KEY ?? '',
    model: env.E2E_AI_MODEL!,
    wire,
    timeoutS: Number(env.E2E_AI_TIMEOUT_S || 1200),
    // Sent on both wires: some servers default to a few hundred tokens, which a thinking model
    // spends on its reasoning before it writes a word of the answer.
    maxTokens: Number(env.E2E_AI_MAX_TOKENS || 16_000),
  }
}

/** A thinking model's reasoning, which is not the answer. */
export function stripThinking(text: string): string {
  let t = text.replace(/<think>[\s\S]*?<\/think>/g, '')
  const end = t.lastIndexOf('</think>')
  if (end >= 0) t = t.slice(end + '</think>'.length)
  const open = t.indexOf('<think>')
  if (open >= 0) t = t.slice(0, open) // cut off mid-thought: no answer after it
  return t.trim()
}

const REASONS: Record<number, string> = {
  408: 'the model server timed out',
  429: 'the model server is rate limiting',
  502: 'bad gateway in front of the model server',
  503: 'the model server is unavailable',
  504: 'the gateway timed out',
  520: 'the model server sent an unknown error (Cloudflare)',
  521: 'the model server is down (Cloudflare)',
  522: 'the connection to the model server timed out (Cloudflare)',
  523: 'the model server is unreachable (Cloudflare)',
  524: 'the model server timed out (Cloudflare)',
  525: 'the TLS handshake with the model server failed (Cloudflare)',
  526: 'the model server certificate is invalid (Cloudflare)',
}

/** One line of plain text: no tags, no runs of whitespace, at most `max` characters. */
export function plainText(text: string, max: number): string {
  const t = text
    .replace(/<(script|style)\b[\s\S]*?<\/\1>/gi, ' ')
    .replace(/<!--[\s\S]*?-->/g, ' ')
    .replace(/<[^>]*>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
  return t.length > max ? `${t.slice(0, max - 1).trimEnd()}…` : t
}

/** What an error body says: an HTML page's title, a JSON error's message, or the text itself. */
function bodyDetail(body: string): { detail: string; html: boolean } {
  const b = body.trim()
  if (/^<(!doctype|html|\?xml)|<\/?(html|head|body)\b/i.test(b)) return { detail: b.match(/<title[^>]*>([\s\S]*?)<\/title>/i)?.[1] ?? '', html: true }
  try {
    const j = JSON.parse(b)
    const m = j?.error?.message ?? j?.error ?? j?.message ?? j?.detail
    if (typeof m === 'string') return { detail: m, html: false }
  } catch {
    // not JSON: the text is the detail
  }
  return { detail: b, html: false }
}

/** An HTTP error from the model server as one short line: `524 — the model server timed out (Cloudflare)`. */
export function httpError(status: number, body: string): string {
  const reason = REASONS[status]
  const { detail, html } = bodyDetail(body)
  const parts = [reason, html && reason ? '' : detail].filter(Boolean)
  return plainText(`${status} — ${parts.join(': ') || 'no body'}`, 160)
}

/** A failed fetch (no HTTP answer) as one short line. */
function fetchError(e: unknown, timeoutS: number): string {
  if (e instanceof Error && (e.name === 'TimeoutError' || e.name === 'AbortError')) return `no answer within ${timeoutS} s`
  const msg = e instanceof Error ? e.message : String(e)
  const code = (e as { cause?: { code?: unknown } })?.cause?.code
  return plainText(typeof code === 'string' ? `${msg}: ${code}` : msg, 160)
}

type Fetch = typeof fetch

export class LLM {
  calls = 0
  ms = 0

  constructor(
    private cfg: LLMConfig,
    private fetchFn: Fetch = fetch,
  ) {}

  get model(): string {
    return this.cfg.model
  }

  private request(system: string, messages: Msg[]): { url: string; headers: Record<string, string>; body: unknown } {
    const { cfg } = this
    const msgs = messages.map((m) => ({ role: m.role, content: redact(m.content) }))
    if (cfg.wire === 'anthropic') {
      const headers: Record<string, string> = { 'content-type': 'application/json', 'anthropic-version': '2023-06-01' }
      if (cfg.apiKey) headers['x-api-key'] = cfg.apiKey
      const url = cfg.baseURL.endsWith('/v1') ? `${cfg.baseURL}/messages` : `${cfg.baseURL}/v1/messages`
      return { url, headers, body: { model: cfg.model, max_tokens: cfg.maxTokens, stream: true, system: redact(system), messages: msgs } }
    }
    const headers: Record<string, string> = { 'content-type': 'application/json' }
    if (cfg.apiKey) headers.authorization = `Bearer ${cfg.apiKey}`
    return {
      url: `${cfg.baseURL}/chat/completions`,
      headers,
      body: { model: cfg.model, max_tokens: cfg.maxTokens, stream: true, messages: [{ role: 'system', content: redact(system) }, ...msgs] },
    }
  }

  /** The answer from a streamed (SSE) or plain JSON body. Streaming keeps bytes flowing, so a
   * proxy that drops an idle request (a tunnel's ~100 s limit) never cuts a long answer. */
  private answer(raw: string): string {
    const anthropic = this.cfg.wire === 'anthropic'
    let text = ''
    let stop: unknown
    const events = raw
      .split('\n')
      .filter((l) => l.startsWith('data:'))
      .map((l) => l.slice(5).trim())
      .filter((d) => d && d !== '[DONE]')
    for (const json of events.length ? events.map((d) => JSON.parse(d)) : [JSON.parse(raw)]) {
      if (anthropic) {
        if (json?.type === 'content_block_delta' && json.delta?.type === 'text_delta') text += json.delta.text
        if (Array.isArray(json?.content)) text += json.content.filter((b: any) => b?.type === 'text').map((b: any) => b.text).join('')
        stop = json?.delta?.stop_reason ?? json?.stop_reason ?? stop
      } else {
        const c = json?.choices?.[0]
        text += c?.delta?.content ?? c?.message?.content ?? ''
        stop = c?.finish_reason ?? stop
      }
    }
    const answer = stripThinking(text)
    if (!answer) throw new LLMError(`the model returned no answer text (stopped: ${stop ?? 'unknown'})`)
    return answer
  }

  /** One answer; a network error or a 5xx/429 is tried twice more. */
  async chat(system: string, messages: Msg[]): Promise<string> {
    const { url, headers, body } = this.request(system, messages)
    let last = ''
    for (let attempt = 0; attempt < 3; attempt++) {
      const started = Date.now()
      this.calls++
      try {
        const res = await this.fetchFn(url, {
          method: 'POST',
          headers,
          body: JSON.stringify(body),
          signal: AbortSignal.timeout(this.cfg.timeoutS * 1000),
        })
        const text = await res.text()
        if (res.ok) return this.answer(text)
        last = httpError(res.status, redact(text))
        if (res.status < 500 && res.status !== 429) break
      } catch (e) {
        if (e instanceof LLMError) throw e
        last = redact(fetchError(e, this.cfg.timeoutS))
      } finally {
        this.ms += Date.now() - started
      }
    }
    // Not the URL: a report carries this text, and the URL can be a secret.
    throw new LLMError(`the model server did not answer (${last})`)
  }
}
