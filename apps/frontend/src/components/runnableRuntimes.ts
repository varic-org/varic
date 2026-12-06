// ─── which dialects actually RUN, per plane and per surface ───────────────────
// The picker refuses a model no runtime here can execute, instead of letting the
// pick fail at send time. That refusal needs a roster, and the roster is decided by
// the SERVER — per surface, because the three surfaces below dispatch through three
// different seams.
//
// THIS FILE EXISTS BECAUSE THE COPIES DRIFTED, and a comment is not a mechanism.
// `harnessDefs.ts` carried the ticket-run roster under a comment claiming Gemini
// rows "stay visible but disabled" while the array on the next line enabled them —
// the sentence had already outlived the value it described. `Inspector.tsx` carried
// the workflow roster as a bare `isLocal ? ['claude', 'codex'] : ['claude']`, and
// went stale the moment `workflow_models._RUNNABLE_DIALECTS` gained Gemini's dialect:
// a Google project is SEEDED with a Gemini model in every agent node
// (workflow_store_seed.seed_agent_model) and the inspector then drew that very row
// disabled, refusing a configuration the engine runs fine.
//
// So: one home, one name per surface, naming the server constant it mirrors
// where there is one — and `apps/frontend/test/runnable_runtimes.test.mjs` reads those
// constants out of the Python and asserts equality. Adding a runtime on the server
// turns that test red here, which is the whole point: the copy cannot silently
// outlive its source.
//
// CHAT AND WORKFLOW AGENT STEPS ARE SERVED, ticket runs are a mirror: `GET /harnesses/`
// states `chat_runtimes` and `agent_runtimes`, and nothing yet states the ticket-run
// roster. The day it does, delete that array too and read the field.
//
// A GATEWAY (a provider whose models are typed, never listed) is named in a roster by its
// own id — its runtime is one a vendor shares, and whether a surface serves it is its own
// answer. The ids are the catalog's (`ID_NAMESPACES`), never written here.
import { ID_NAMESPACES } from '../providers/modelIds_gen'

/** Every runtime the catalog names: the CLIs plus `endpoint`, the user's own server (it and
 *  Gemini run on pi, `services/runner/runtime/pi.py`). */
const ALL_RUNTIMES = ['claude', 'codex', 'pi', 'endpoint']

/** Ticket runs — the runner dispatches per dialect for the whole ticket lifecycle, and a
 *  gateway's models on pi. Mirrors `services/backend/devtools/api/harnesses.py`
 *  `RUNNABLE_RUNTIMES`. */
export const TICKET_RUN_RUNTIMES = [...ALL_RUNTIMES, ...ID_NAMESPACES]

/** Chat has NO list here: the server states it. `GET /harnesses/` carries `chat_runtimes`
 *  for the project the picker is open on, read off the gate the stream route runs
 *  (`services/backend/devtools/api/chat_modes.py` `chat_runtimes`), and the picker offers
 *  exactly those. The two lists that used to sit here drifted both ways at once: a local
 *  project was offered ChatGPT, Gemini and its own server while the server refused all
 *  three, and a cloud project was refused all three while the server ran them.
 *
 *  What is left is the answer while a reply is still in flight: every runtime, singling
 *  out no vendor, and no gateway (only the server knows whether it is switched on). The
 *  server refuses honestly at send for anything it cannot run. */
export const CHAT_RUNTIMES_UNSERVED = ALL_RUNTIMES

/** Workflow agent steps have no list here either: `GET /harnesses/` carries `agent_runtimes`,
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
  ticketRun: TICKET_RUN_RUNTIMES,
  chatUnserved: CHAT_RUNTIMES_UNSERVED,
  workflowAgentUnserved: WORKFLOW_AGENT_RUNTIMES_UNSERVED,
}
