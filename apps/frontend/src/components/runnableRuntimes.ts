// ─── which dialects actually RUN, per plane and per surface ───────────────────
// The picker refuses a model no runtime here can execute, instead of letting the
// pick fail at send time. That refusal needs a roster, and the roster is decided by
// the SERVER — per surface, because the three surfaces below dispatch through three
// different seams.
//
// One home, one name per surface, naming the server constant it mirrors where there is
// one: `apps/frontend/test/runnable_runtimes.test.mjs` reads those constants out of the
// Python and asserts equality, so a runtime added on the server turns that test red here.
//
// CHAT AND WORKFLOW AGENT STEPS ARE SERVED, the model roster is a mirror: `GET /models/`
// states `chat_runtimes` and `agent_runtimes`, and nothing states what a scope's model may be.
//
// A GATEWAY (a provider whose models are typed, never listed) is named in a roster by its
// own id — its runtime is one a vendor shares, and whether a surface serves it is its own
// answer. The ids are the catalog's (`ID_NAMESPACES`), never written here.
import { ID_NAMESPACES } from '../providers/modelIds_gen'

/** Every runtime the catalog names: the CLIs plus `endpoint`, the user's own server (it and
 *  Gemini run on pi). */
const ALL_RUNTIMES = ['claude', 'codex', 'pi', 'endpoint']

/** What a project's or workspace's model may be: every runtime, and a gateway's models on pi.
 *  Mirrors the backend's `RUNNABLE_RUNTIMES` (`services/backend/devtools/api/`). */
export const MODEL_RUNTIMES = [...ALL_RUNTIMES, ...ID_NAMESPACES]

/** Chat has NO list here: the server states it. `GET /models/` carries `chat_runtimes`
 *  for the project the picker is open on, read off the gate the stream route runs
 *  (`services/backend/devtools/api/chat_modes.py` `chat_runtimes`), and the picker offers
 *  exactly those.
 *
 *  What is stated here is the answer while a reply is still in flight: every runtime, singling
 *  out no vendor, and no gateway (only the server knows whether it is switched on). The
 *  server refuses honestly at send for anything it cannot run. */
export const CHAT_RUNTIMES_UNSERVED = ALL_RUNTIMES

/** Workflow agent steps have no list here either: `GET /models/` carries `agent_runtimes`,
 *  read off the gate a save runs (`chat_modes.agent_runtimes`). Unserved, the same answer
 *  as chat's. */
export const WORKFLOW_AGENT_RUNTIMES_UNSERVED = ALL_RUNTIMES

/** Whether `roster` is that in-flight answer (the read unanswered, or failed) rather than the
 *  server's: a gateway it does not name is then UNKNOWN here, never refused. */
export const rosterUnserved = (roster: string[] | undefined): boolean => roster === ALL_RUNTIMES

export function chatRuntimes(served: string[] | undefined): string[] {
  return served ?? CHAT_RUNTIMES_UNSERVED
}

export function workflowAgentRuntimes(served: string[] | undefined): string[] {
  return served ?? WORKFLOW_AGENT_RUNTIMES_UNSERVED
}

// Read by the parity test, which has to pin every roster this file states — a new
// one that nobody adds here would be asserted against nothing, which is the failure
// mode the file was written to end.
export const ROSTERS: Record<string, string[]> = {
  model: MODEL_RUNTIMES,
  chatUnserved: CHAT_RUNTIMES_UNSERVED,
  workflowAgentUnserved: WORKFLOW_AGENT_RUNTIMES_UNSERVED,
}
