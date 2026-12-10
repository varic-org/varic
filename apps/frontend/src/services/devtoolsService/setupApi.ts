import api, { csrfHeaders } from '../axios'
import { responseDetail } from '../../utils/apiError'
import { apiBase } from './streamingApi'
import { frameEnd } from './setupFrameEnd'
import type { Autonomy, SetupAsk, SetupFrame, SetupQueued, SetupRecipe, SetupStatus } from './setupTypes'

/** What the person says to setup: a message, or the answer to one of its questions. An empty
 *  `say` starts the run that what was queued during a Stop opens. */
export type SetupTalk = { say: string } | { answer: { id: string; value: unknown } }

/** The two ways a talk POST can come back other than as a stream. */
export interface TalkHooks {
  /** A run was live and took it (202 `{delivered}`): no stream, the live one carries on. */
  onDelivered?: () => void
  /** A Stop was landing, so the server kept it as the next run's opening (202 `{next}`). */
  onNext?: () => void
  /** Nothing was live, so it started a run and this is its stream. */
  onOpen?: () => void
  /** The pipe died but the run did not — it carries on without this page. Without it the
   *  loss is reported through `onError`. */
  onLost?: (detail: string) => void
  /** A status question the server answered itself (202 `{status_reply}`): nothing reached the
   *  run, and this is the reply (R733). */
  onReplied?: (reply: string) => void
  /** Setup asked before starting anything (202 `{asks}`): which branch is the main one. */
  onAsked?: (asks: SetupAsk[]) => void
}

/** A raw JSON line that is one of the 202 answers (`delivered`, `next`, queued for a box). */
function opened202(line: string): boolean {
  try {
    const o = JSON.parse(line) as { delivered?: boolean; next?: boolean; state?: string; kind?: string; status_reply?: string; asks?: unknown }
    return !o.kind && (Boolean(o.delivered) || Boolean(o.next) || o.state === 'queued' || typeof o.status_reply === 'string' || Array.isArray(o.asks))
  } catch { return false }
}

/** Silence longer than this means the pipe died; a capture step can legitimately be slow. */
const SETUP_STALL_TIMEOUT_MS = 180_000

/**
 * Drive one setup stream. Every frame carries `kind`; exactly one terminal frame
 * (`done` or `error`) ends it, and a stream that stops without one is reported as lost
 * rather than leaving the page waiting forever.
 */
function streamSetup(
  path: string,
  projectId: number,
  body: object,
  onFrame: (frame: SetupFrame) => void,
  onDone: (frame: SetupFrame) => void,
  onError: (detail: string) => void,
  onQueued: (q: SetupQueued) => void = () => {},
  hooks: TalkHooks = {},
): AbortController {
  const controller = new AbortController()
  let terminal = false
  let stallTimer: ReturnType<typeof setTimeout> | undefined
  const lost = (detail: string) => (hooks.onLost ?? onError)(detail)
  const clearStall = () => { if (stallTimer !== undefined) { clearTimeout(stallTimer); stallTimer = undefined } }
  const armStall = () => {
    clearStall()
    stallTimer = setTimeout(() => {
      if (terminal) return
      terminal = true
      // "so it was stopped" was true when closing the pipe cancelled the run. It no longer
      // is: this abort ends the WATCHING and nothing else, and the run carries on and records
      // itself if it verifies. Saying it was stopped would be the one lie this stream tells.
      lost('Setup went quiet for three minutes, so varic stopped following it here. The run itself carries on, and records what it works out.')
      controller.abort()
    }, SETUP_STALL_TIMEOUT_MS)
  }

  // THE HAND-OVER. A server that cannot hold one request for a whole run (a box's run, under
  // gunicorn's 300s ceiling) ends it on a `follow` frame naming the body to post next. Posting
  // it here, on the same controller and the same callbacks, keeps this ONE stream to the
  // page: same thread, Stop and the composer still live, nothing re-read.
  let opened = false
  const open = (payload: object): Promise<void> => fetch(`${apiBase()}${path}?project_id=${projectId}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...csrfHeaders() },
    credentials: 'include',
    body: JSON.stringify(payload),
    signal: controller.signal,
  }).then(async res => {
    // No stream behind a 202: either a live run took what was said (`delivered`), or no box
    // is connected yet and the press is queued (R425). Read as a stream, either one was a
    // pipe with no frames in it, reported as a dropped connection.
    const accepted = (body: SetupQueued & { delivered?: boolean; next?: boolean; status_reply?: string; asks?: SetupAsk[] }) => {
      clearStall()
      terminal = true
      if (Array.isArray(body.asks)) hooks.onAsked?.(body.asks)
      else if (typeof body.status_reply === 'string') hooks.onReplied?.(body.status_reply)
      else if (body.delivered) hooks.onDelivered?.()
      else if (body.next) hooks.onNext?.()
      else onQueued(body)
    }
    if (res.status === 202) { accepted(await res.json()); return }
    if (!res.ok || !res.body) {
      clearStall()
      onError(await responseDetail(res, 'Setup could not start.'))
      return
    }
    // Once, at the first frame: a hand-over (`follow`) is the SAME stream, and calling it again
    // re-started the page's run on its own pipe — which aborted that pipe, and the tab stopped
    // hearing the run. Not before: a proxied 202 is a 200 with no frame in it.
    const openOnce = () => { if (!opened) { opened = true; hooks.onOpen?.() } }
    const reader = res.body.getReader()
    const decoder = new TextDecoder()
    let buf = ''
    let next: object | null = null
    armStall()
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      armStall()
      buf += decoder.decode(value, { stream: true })
      const lines = buf.split('\n')
      buf = lines.pop() ?? ''
      for (const line of lines) {
        // The desktop proxies a cloud project's 202 as the raw JSON body under a 200 stream.
        if (line.startsWith('{') && !opened202(line)) continue
        if (line.startsWith('{')) { accepted(JSON.parse(line)); return }
        if (!line.startsWith('data: ')) continue
        const raw = line.slice(6).trim()
        if (!raw) continue
        openOnce()
        try {
          const frame = JSON.parse(raw) as SetupFrame
          if (frame.event === 'follow' && frame.body) { next = frame.body; continue }
          const end = frameEnd(frame)
          if (end.end === 'error') { clearStall(); terminal = true; onError(end.detail) }
          else if (end.end === 'done') { clearStall(); terminal = true; onDone(frame) }
          else onFrame(frame)
        } catch { /* a malformed line is not a reason to drop the stream */ }
      }
    }
    clearStall()
    if (!terminal && opened202(buf.trim())) { accepted(JSON.parse(buf.trim())); return }
    if (!terminal && next) return open(next)
    // Same correction: a dropped connection is not a cancelled run, and "nothing was
    // recorded" pre-judges a run that is still going and may yet record itself.
    if (!terminal) lost('The connection dropped before setup finished. The run carries on without this page, and records what it works out.')
  }).catch(err => {
    clearStall()
    if ((err as Error).name !== 'AbortError') onError('Setup could not start.')
  })
  open(body)
  return controller
}

export const setupApi = {
  /** Cheap enough for project open: evaluates the end predicate and starts nothing. */
  getStatus: (projectId: number): Promise<SetupStatus> =>
    api.get('/api/devtools/setup/status/', { params: { project_id: projectId } })
      .then(r => r.data as SetupStatus),

  /** Work out how to run it and try it: an auto-try with nothing said. Writes nothing —
   *  recording is a separate call. */
  capture: (
    projectId: number,
    approve: string[],
    onFrame: (f: SetupFrame) => void,
    onDone: (f: SetupFrame) => void,
    onError: (d: string) => void,
    onQueued?: (q: SetupQueued) => void,
    hooks?: TalkHooks,
  ): AbortController =>
    streamSetup('/api/devtools/setup/capture/', projectId, { approve }, onFrame, onDone, onError, onQueued, hooks),

  /** Talk to setup. To a live run this is delivered into the SAME run (202, no stream);
   *  with nothing live it starts one, what was said as its first message, and streams it.
   *  Same path as `capture` — the parity gate's declared list is shrink-only. */
  talk: (
    projectId: number,
    body: SetupTalk,
    onFrame: (f: SetupFrame) => void,
    onDone: (f: SetupFrame) => void,
    onError: (d: string) => void,
    onQueued: (q: SetupQueued) => void,
    hooks: TalkHooks,
  ): AbortController =>
    // `replies`: this client renders a status reply the server gives at once (R733).
    streamSetup('/api/devtools/setup/capture/', projectId, 'say' in body ? { ...body, replies: true } : body, onFrame, onDone, onError, onQueued, hooks),

  /** "I'll tell you how": remembered by the server, so a reload goes straight to the brief.
   *  Starts nothing. Same path, for the parity gate's reason below. */
  chooseTell: (projectId: number): Promise<void> =>
    api.post('/api/devtools/setup/capture/', { mode: 'tell' }, { params: { project_id: projectId } })
      .then(() => undefined),

  /** Auto / Manual (R439): remembered for the project, and a live run follows it from its next
   *  step — a flip to Auto answers the open permission cards it covers. Starts nothing. Same
   *  path, for the parity gate's reason below. */
  setAutonomy: (projectId: number, autonomy: Autonomy): Promise<void> =>
    api.post('/api/devtools/setup/capture/', { autonomy }, { params: { project_id: projectId } })
      .then(() => undefined),

  /** The model setup runs on (R732): '' is the project's AI. Saved for the project; refused
   *  (409) while a run is live. Same path, for the parity gate's reason below. */
  setSetupModel: (projectId: number, model: string): Promise<void> =>
    api.post('/api/devtools/setup/capture/', { setup_model: model }, { params: { project_id: projectId } })
      .then(() => undefined),

  /** Stop the run that is going for this project.
   *
   *  It rides the CAPTURE path with a `stop` flag rather than a path of its own: the parity
   *  gate requires every path this file calls to exist on both planes, and the declared list
   *  is a shrink-only ratchet. It claims nothing and starts nothing — it sets the flag and
   *  returns, so call it BEFORE aborting the stream. Aborting alone no longer stops anything:
   *  a closed pipe is a switched tab or a wi-fi blip as often as it is a decision. */
  stop: (projectId: number): Promise<void> =>
    api.post('/api/devtools/setup/capture/', { stop: true }, { params: { project_id: projectId } })
      .then(() => undefined),

  /** Start it up from the recorded recipe. No model is involved. */
  run: (
    projectId: number,
    onFrame: (f: SetupFrame) => void,
    onDone: (f: SetupFrame) => void,
    onError: (d: string) => void,
  ): AbortController =>
    streamSetup('/api/devtools/setup/run/', projectId, {}, onFrame, onDone, onError),

  /** Save the RUNBOOK this run produced (setup v2). Writes three files: the prose and the
   *  plan into `.varic/` where git will take them, and the host-only observations into
   *  `.varic_record/`, which is never committed. `commit_paths` names the two that have to be
   *  committed for a teammate to get any of this. The server refuses a run that never came up. */
  recordRunbook: (projectId: number, body: { runbook: string; app_url?: string; end_check?: unknown[]; invented?: unknown[]; verified?: boolean; partial?: boolean; commands?: unknown[] }): Promise<{ recorded: boolean; path: string; plan_path: string; commit_paths: string[]; change: { path: string; committed: boolean; note: string } }> =>
    api.post('/api/devtools/setup/record/', body, { params: { project_id: projectId } })
      .then(r => r.data),

  /** Save a recipe the run verified. The server refuses anything else. */
  record: (projectId: number, recipe: SetupRecipe): Promise<{ recorded: boolean; path: string; change: { path: string; committed: boolean; note: string } }> =>
    api.post('/api/devtools/setup/record/', { recipe }, { params: { project_id: projectId } })
      .then(r => r.data),

  /** Forget what varic knows. Does not undo anything setup did to the machine. */
  forget: (projectId: number): Promise<{ forgotten: boolean; note: string }> =>
    api.post('/api/devtools/setup/forget/', null, { params: { project_id: projectId } })
      .then(r => r.data),
}
