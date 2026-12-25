// The connection wire shapes, split out of connectionService.ts so the calls and the
// shapes they carry sit in siblings — the devtoolsService/ convention. API types, so
// they stay beside their service rather than moving to src/types/.
// mirrors backend/agentbuilder/api_workflow.py ConnectionRow / ConnectionIn

/**
 * Which SOURCE drove which SURFACE before the credential consolidation — R293's answer
 * to "which key was billing last week?". Written by adoption onto the LOSING row of a
 * conflict; the values are source names (`connection` | `credential`), never vendors.
 * Open-ended on purpose: a third surface added server-side must render, not vanish.
 */
export interface WasEffective {
  [surface: string]: string | undefined
}

export type PublicConfigValue = string | number | boolean | string[] | WasEffective | null

/**
 * `public_config` is NOT `Record<string, string>`, and typing it that way was a lie that
 * typechecked: `was_effective` is a nested object, `conflict` a boolean,
 * `conflict_winner_id` a number and `token_scopes` a list. A cast at the read sites would
 * have compiled and still been wrong, so the type is widened here instead.
 *
 * The named keys mirror `services/credentials_core/provenance.py`, which is where they are
 * DEFINED — they are persisted strings written by one plane's backfill and read by the
 * other's resolver and by this UI. The index signature carries everything else: the user's
 * own connection fields (`host`, `port`, `channels`, …) and `repo`, which is a
 * write-through display mirror of `Project.github_repo` rather than a source of truth.
 */
export interface ConnectionPublicConfig {
  adopted_from?: string
  adopted_on?: string
  conflict?: boolean
  conflict_winner_id?: number
  was_effective?: WasEffective
  validated_at?: string | null
  token_scopes?: string[]
  validation_error?: string
  repo?: string
  [key: string]: PublicConfigValue | undefined
}

/**
 * What a stored credential's STAMPS mean, classified by `credentials_core.state` and served
 * by both planes. The UI's own two extra states (`unset` — no record at all; `checking` — a
 * render flag over an in-flight request) are added in `credentialState.ts`; they are not
 * things a row can be, so they are not on the wire.
 *
 * `stored` is the one a reader may not have met: the secret is saved and NOTHING HERE CAN
 * ASK about it — most of the catalog has no vendor check on either plane. It is distinct
 * from `unchecked` because "not checked yet" promises a check that will never arrive.
 *
 * `expired` is the vendor saying the GRANT IS GONE, which is not the same as a refusal:
 * `invalid` means "this secret is wrong, give me another one" and `expired` means "this is
 * the right account, sign in to it again". Two remedies, so two states — a screen can only
 * offer a button for a distinction it can see. It sits OUTSIDE `credentials_core.USABLE`, so
 * a run refuses on it rather than failing halfway through on whatever the vendor returns.
 */
export type RecordState = 'valid' | 'invalid' | 'unchecked' | 'stored' | 'expired'

export interface Connection {
  id: number
  integration: string
  name: string
  public_config: ConnectionPublicConfig
  secret_keys: string[] // which secret fields are set — never the values
  /**
   * WHICH row the resolver would spend, among this project's rows for this integration.
   * SERVED, never re-derived. This surface briefly worked it out for itself, from
   * `credentials_core.preference_key`'s three rules rewritten in TypeScript — a second
   * precedence in a second language, which is the defect this whole phase exists to
   * delete. It had already gone wrong the same way the Python side once did: its
   * creation-order tiebreak was the array index, and cloud's `list_connections` serves
   * `Connection.Meta.ordering` = `['integration', 'name']`, so between two rows a user
   * made it ranked them ALPHABETICALLY and a rename silently changed which credential
   * this screen said was acting.
   */
  acts: boolean
  /**
   * WHAT THIS ROW'S STAMPS MEAN. SERVED, never re-derived — the same lesson as `acts`, and
   * this one had already cost something: the rule lived here in TypeScript AND in cloud's
   * `_validation_state`, and the two disagreed about the most common row in the product. An
   * unstamped connection read USABLE to the run gate, which spent it, and `unchecked` to
   * this screen, which told the user it was unverified. `credentials_core.state` classifies
   * a row once and both readers are handed the answer.
   */
  state: RecordState
  /**
   * Whether `POST /connections/{id}/validate/` can produce a verdict for this row AT ALL.
   * False for ~20 of the 23 catalog integrations and for the local Claude subscription, and
   * the reason `Check now` is not offered on rows where it could only 400.
   *
   * A property of (integration, plane), not of the row: a Slack connection the OAuth
   * callback vouched for is `valid` and still cannot be re-asked from here.
   */
  can_check: boolean
  /** The recorded failure is a check that never REACHED the vendor, not a refusal. `state`
   *  is still `invalid`, as stored. Absent on a backend older than the field. */
  unreached?: boolean
  /**
   * WHETHER A RUN MAY SPEND THIS ROW. A SECOND AXIS, never another `state`: a turned-off
   * connection is still perfectly valid, so folding "off" into the state vocabulary would
   * make turning it back on mean "turn it on and find out".
   *
   * SERVED, never held in tab state. Release 2 attaches connections as tools at a node, and
   * turning one off has to have a visible effect there — a flag this screen kept to itself
   * could not have one.
   *
   * `credentials_core.resolve` is what actually refuses to spend a disabled row, on both
   * planes, above every rung including an explicitly named connection. This field is what
   * the screen reads; it is not what enforces anything.
   */
  enabled: boolean
  /** On a save's answer only: the server accepted plain http to an allowed private host
   *  (R797 §5) and says so in one line. '' otherwise. */
  note?: string
  /** SERVED: what it is, whatever its details say. '' is an account Varic uses itself. */
  kind?: 'source' | 'database' | ''
  /** Who may use it, and what THIS reader may do. Read through `utils/connectionAccess`:
   *  a row its reader may not use arrives with its details removed. */
  access?: 'everyone' | 'restricted'
  can_use?: boolean
  can_manage_access?: boolean
  /** Limited, and at least one agent holds it. */
  has_agents?: boolean
}

export interface ConnectionAccessMember {
  kind: 'member'
  user_id: number
  username: string
  email: string
  status: string
}

export interface ConnectionAccessAdmin {
  user_id: number
  username: string
  email: string
  role: string
}

/** An agent that holds it: anyone who talks to the agent can get answers through it. */
export interface ConnectionAccessAgent {
  agent_id: number
  name: string
  project_id: number | null
  /** Its project was deleted: kept while held, never added again. */
  project_deleted: boolean
}

/** `GET`/`PUT /connections/{id}/access/`. `refusal`, `members`, `always` and `agents` are
 *  filled only for someone who decides. */
export interface ConnectionAccess {
  access: 'everyone' | 'restricted'
  can_use: boolean
  can_manage_access: boolean
  refusal: string | null
  members: ConnectionAccessMember[]
  always: ConnectionAccessAdmin[]
  agents: ConnectionAccessAgent[]
}

export interface ConnectionAccessIn {
  access: 'everyone' | 'restricted'
  /** The whole set; left out, the set stays as it is. */
  user_ids?: number[]
  /** The whole set of agents; left out, it stays as it is. */
  agent_ids?: number[]
}

export interface ConnectionIn {
  project_id?: number
  workspace_id?: number
  integration: string
  name: string
  // WRITES are strings only — the editor never sends back provenance, and the backend
  // MERGES rather than replaces (devtools/test_conn_public_config.py) precisely so the
  // typed keys above survive a save they were not part of.
  public_config?: Record<string, string>
  secrets?: Record<string, string> // only non-empty values are written
  // NO `enabled`. A PUT is a form save, and a form that did not send the field would default
  // it back to true and silently undo a turn-off; `connectionService.setEnabled` is the only
  // writer, which also keeps a toggle from replacing `public_config` on its way past.
}

/** Connect with sign-in, M1's body: an existing row (Reconnect), a preset, or a typed address. */
export interface SignInStartIn {
  project_id?: number
  workspace_id?: number
  conn_id?: number
  preset_id?: string
  url?: string
  name?: string
  /** The desktop app: the vendor's page opens in the system browser. */
  desktop: boolean
}

export interface SignInStart {
  conn_id: number
  /** '' when the vendor could not be asked; `error_code` says why. */
  authorize_url: string
  error_code: string
}

/** M3: where one row's sign-in stands. */
export interface SignInStatusOut {
  state: 'waiting' | 'connected' | 'needs_sign_in' | 'expired' | 'error'
  reason: '' | 'expired' | 'left' | 'moved'
  connected_by_name: string
  connected_by_you: boolean
  connected_at: string | null
  error_code: '' | 'access_denied' | 'refused_address' | 'other'
}
