import type { AttachOriginAsk, AttachOriginResult } from './messagesProjects'
import type { ProjectsAsk, ProjectsResult } from './messagesProjects'
import type { ChangeRow } from '../packet/draftSummary'
import type { EvidencePacket } from './packet'
// The two ARMABLE modes (Pick and Region; a measurement is made inside Pick). Deliberately not CaptureMode, which also carries
// 'devtools_capture' — and that is STILL the right distinction now that the mode row has a
// button for DevTools capture (2026-08-26). That control never takes the pointer and is
// not exclusive with them; it is in the row, it is not one of them, and nothing that
// arms an overlay mode may be reachable through it.
import type { Mode } from '../overlay/modeDock'
import type { VerdictKind } from '../devtools/captureVerdict'

/**
 * The content-script <-> service-worker protocol.
 *
 * THE AUTH TOKEN NEVER APPEARS IN THIS FILE, AND THAT IS THE POINT. The content script
 * shares a DOM with the customer's own JavaScript; it must not share our credential. Every
 * authenticated call is made by the service worker, on the extension's own origin, and the
 * content script's only reach into it is these messages. `src/tooling/bundleGuard.js`
 * enforces at build time that nothing under src/background ever lands in the content bundle
 * — so this is a property of the build, not of anybody's discipline.
 */
export type ContentToWorker =
  | { kind: 'submit-build'; packet: EvidencePacket }
  | {
      kind: 'create-asset'
      role: string
      w: number
      h: number
      sha256: string
      data_base64: string
    }
  | { kind: 'auth-status' }
  | { kind: 'capture-viewport'; format: ShotFormat }
  // The draft lives in the WORKER, keyed by the tab id Chrome puts on the sender. Neither
  // of these carries a tab id: a page that could name its own tab could read or overwrite
  // another tab's marks, and the whole point of moving the draft here is that the browser
  // answers "which tab is this" rather than the page.
  | { kind: 'draft-save'; draft: unknown }
  // The branch picked for the NEXT build on this tab, saved the instant it is chosen. It is
  // not folded into `draft-save` because the case that matters is the one with no draft yet:
  // a designer picks a release branch and then walks to the page they mean to mark up.
  | { kind: 'branch-save'; branch: string; origin: string }
  // `origin` is the tab's OWN location.origin. The worker cannot read a tab's URL without
  // the `tabs` permission, so the page tells it — and that is what decides whether a stored
  // draft still belongs to where this tab now is.
  | { kind: 'draft-load'; origin: string }
  // Sign-in is the WORKER's job: it holds the credential and it is the only context that
  // may fetch the mint endpoint with the human's session cookie.
  | { kind: 'sign-in' }
  // Handed over by the app's connect page, forwarded by the content script. The token is
  // never held in the page — it crosses this hop and lives in the worker.
  | { kind: 'token-granted'; token: string; account: string }
  | { kind: 'sign-out' }
  | { kind: 'server-set'; origin: string | null } // R730, panel-only: background/serverSwitch.ts
  // Crops are shelved in the worker so they survive the page they were taken on.
  | { kind: 'crop-save'; asset_id: string; media_type: string; data_base64: string }
  // `tab_id` is supplied BY THE PANEL, which knows which tab its list came from. A message
  // from the panel carries no `sender.tab` — it is an extension page, not a tab — and
  // leaving the worker to guess from "whichever tab is focused" is a race the panel does
  // not need to lose. A CONTENT SCRIPT's tab id still comes from Chrome and this is ignored.
  | { kind: 'crop-load'; asset_id: string; tab_id?: number }
  // WHERE IS MY BUILD. Asked by the PANEL, answered by the worker, for the same reason every
  // other authenticated call is: the poll endpoint is bearer-authenticated and the token
  // lives here. A panel that fetched it directly would need the credential the whole design
  // keeps out of it.
  | { kind: 'build-status'; build_id: string }
  // WHICH PROJECT IS THIS SITE. Asked by the PANEL only — see the sender gate in
  // serviceWorker.ts: the content script is injected into every http(s) page, and an ungated
  // handler would turn any page into an oracle for the designer's own project list.
  //
  // The origin comes from the PAGE (`location.origin`), relayed through the panel, because
  // the worker cannot read a tab's URL without the `tabs` permission — the same reason
  // `draft-load` carries one.
  | { kind: 'site'; origin: string }
  // WHICH BRANCHES THIS SITE'S REPO HAS. Panel-only, behind the same sender gate and for the
  // same reason as `site`: an ungated handler would let any page read back the branch names of
  // the designer's own repository, one origin per question.
  //
  // `q` IS A SUBSTRING, case-insensitively, over every branch in the repo — the SAME question
  // the panel's local filter asks of the page it holds, which is what makes that filter an
  // instant preview of this answer rather than a second kind of truth. '' means the unfiltered
  // first page (the pre-existing behaviour, and the only shape the route caches).
  //
  // NOTHING ABOUT ITS BYTES IS THE PANEL'S BUSINESS. It travels as a query parameter and
  // reaches GitHub as a GraphQL variable, so there is nothing to quote and nothing to reject;
  // only its length is capped (`branchAction.MAX_FILTER`), because nothing longer can be
  // inside a branch name. v1 policed the bytes because `q` landed in a URL path segment.
  | { kind: 'branches'; origin: string; q: string }
  // THE PICKER'S TWO, defined in messagesProjects.ts (this file is at the 500-line ceiling).
  // Both ride the SAME sender gate as `site`/`branches`: one returns the designer's whole
  // project roster in a single call, the other is the panel's only write on that gate.
  | ProjectsAsk
  | AttachOriginAsk

/**
 * A screenshot of the visible tab, taken BY THE WORKER and handed back as a data URL.
 *
 * It has to be the worker: `chrome.tabs.captureVisibleTab` is not exposed to content scripts
 * at any permission level. This is the one message that carries page pixels back across the
 * boundary — which is fine, and is not the same thing as carrying the credential. The image
 * came from the page in the first place; the token never has and never will (bundleGuard.js
 * enforces that on the emitted bundle, so it is a property of the build).
 *
 * `format` is limited to what `captureVisibleTab` itself accepts. PNG for anything that gets
 * compared pixel-by-pixel — JPEG's ringing around text would land right on the witness's
 * per-channel threshold. Crops are re-encoded to WebP afterwards, in the page.
 */
export type ShotFormat = 'png' | 'jpeg'
export type ViewportShot =
  | { ok: true; data_url: string; taken_at: number }
  | { ok: false; error: string }

/** Sent to the content script by the panel (or the worker). Carries no credentials. */
export type ToContent =
  | { kind: 'ping' }
  | { kind: 'overlay-toggle'; on: boolean }
  /**
   * The side panel's mode row. `mode: null` disarms — the panel is docked and stays open, so
   * unlike the popup it has a visible "no mode is armed" state and needs a way back to it.
   */
  | { kind: 'overlay-mode'; mode: Mode | null }
  /**
   * The panel has gone. Take the overlay off the page entirely — not just disarm it.
   *
   * Disarming leaves the mode dock sitting on the customer's page with nothing driving it,
   * which is a control the designer cannot use and did not ask to keep. The overlay is
   * rebuilt on the next arm, so removing it costs nothing.
   */
  | { kind: 'overlay-close' }
  | { kind: 'build-now' }
  | { kind: 'devtools-start' }
  | { kind: 'devtools-capture' }
  | { kind: 'devtools-discard' }
  /**
   * IS A BASELINE BEING HELD ON THIS TAB, AND HOW MANY CAPTURES HAVE READ IT?
   *
   * The recording lives in the page, and the panel outlives any one page: switching tabs
   * changes which document the panel is pointed at without telling it anything. The card this
   * control replaced could get away with a stale flag because it also drew "Start recording"
   * beside it; a lit button in the mode row cannot — it would offer Capture against a page
   * that has no baseline, and the press would silently take one. The panel asks on every
   * repaint (`refreshList`), which is also every tab switch and every focus.
   */
  | { kind: 'devtools-state' }
  /** What the change list draws. See packet/draftSummary.ts for why it is rows, not a packet. */
  | { kind: 'draft-list' }
  | { kind: 'entry-remove'; entry_id: string }
  | { kind: 'draft-clear' }
  /**
   * "Mark up this page", pressed over a session that has already been sent.
   *
   * A SENT DRAFT IS SPENT (§7): its `build_id` and `idempotency_key` are the server's, so the
   * next mark was already going to open a fresh draft. This message runs that SAME path early
   * — `markingOn()` in the content script, no second minting route — so the designer arrives
   * on a clean marking screen instead of the sent build's frozen list. Over an UNSENT draft it
   * is a no-op: renewing must never discard work in progress. Replies with `DraftListResult`,
   * exactly like `draft-list`.
   */
  | { kind: 'draft-renew' }
  /**
   * WHICH BRANCH THE NEXT BUILD OPENS AGAINST. '' hands the question back to the project
   * default.
   *
   * IT GOES TO THE PAGE, not to the worker and not into the panel's own memory, because the
   * page is what builds the packet: `contentScript.site()` stamps `branch` and `branch_source`
   * onto the draft, and the backend reads the branch ONLY when the source says a human chose
   * it. Any other home for this value would be a second copy of the one field whose wrong
   * value resolves a designer's marks against the wrong tree — and the panel would be drawing
   * its copy while the packet carried the other. It also gets the two lifetimes right for
   * free: it survives every panel repaint (the panel re-reads it with the mark list), and it
   * cannot ride a build made on another origin — the page keeps it per tab STAMPED WITH THAT
   * ORIGIN (`branch-save`), and the worker drops it on leaving. It used to rely on the
   * document dying instead, which silently stopped being true once the choice had to outlive
   * "no marks yet" to be worth making at all.
   */
  | { kind: 'branch-choose'; branch: string }

/**
 * Sent by the content script to NOBODY IN PARTICULAR after the draft changes.
 *
 * A docked panel outlives the mark it is showing, which the popup never did: the popup was
 * closed while the designer picked. So the page announces, and any panel that happens to be
 * open re-reads. Deliberately not a reply on an open port — a port that must be reconnected
 * every time the service worker sleeps is a second lifecycle to get wrong, for a list that
 * costs a single message to re-fetch.
 */
export type DraftBroadcast = { kind: 'draft-changed' }

/**
 * What a session row is drawn from — the draft's own identity, which only the page can answer.
 *
 * THE DRAFT IS THE SESSION. `build_id` is minted once when the draft is created, so it is a
 * stable key for the row long before there is a build to point at, and it is the id the poll
 * will use afterwards. `title` is `document.title` of the page the session began on, which is
 * what the row is auto-named after (`Pricing — Test Co`).
 */
export type DraftSession = {
  build_id: string
  title: string
  created_at: string
  /** ISO once Build was accepted, '' while it is still being marked up. */
  sent_at: string
  /** Every page these marks were made on, first-marked first. */
  pages: string[]
}

/** The reply to `draft-list`: the current state of the draft, as list rows. */
export type DraftListResult = {
  kind: 'draft'
  rows: ChangeRow[]
  /** Host + path of the page these marks were made on — the mock's section label. */
  route: string
  /**
   * `null` when the tab has no draft yet, and OPTIONAL because the panel and the content
   * script are separately loaded bundles: a designer can be on a page injected before the
   * extension updated. The panel then draws no session row rather than throwing over the
   * whole list — the trap `assetId` and `details` both sprang before it.
   */
  session?: DraftSession | null
  /**
   * The page's own `location.origin` — scheme and host, no path.
   *
   * SEPARATE FROM `route`, and the separation is the whole point. `route` is
   * `host + pathname`, which is a LABEL: it has no scheme, so the backend's
   * `ProjectSiteOrigin.normalize` bails on it and returns it unchanged, matching no row.
   * Passing it as `?origin=` would report every correctly-connected site as unconnected,
   * forever, with nothing on screen or in a log to say why. The panel cannot get the origin
   * from Chrome (no `tabs` permission, no host permission for customer sites), so the page
   * says it on a round trip the panel already makes on every repaint.
   *
   * '' when there is no page to ask (a chrome:// tab, a tab that predates the extension).
   */
  origin?: string
  /**
   * The origin the MARKS were made on, which is not always where the tab is now.
   *
   * A build covers one origin — `packetDraft` stamps `site.origin` when the draft is created
   * and `toPacket` sends that, not wherever the tab has since wandered. So a draft that
   * outlives a cross-origin navigation would open its pull request in the FIRST site's
   * project while the panel, which checks the site in front of it, names the second one's.
   * The worker drops a stale-origin draft on `draft-load` and that is the primary defence;
   * this field is what lets the panel refuse to build rather than trust that it worked.
   *
   * '' when there is no draft.
   */
  marks_origin?: string
  /**
   * The branch the next build opens against, '' for the project default.
   *
   * THE PAGE IS ASKED, EVERY REPAINT, rather than the panel remembering what it sent. That is
   * what makes the line on screen and the field in the packet the same value by construction —
   * `site()` builds both from this one variable — and it is why the choice survives a panel
   * repaint without anything having to survive it.
   *
   * Optional for the same reason `origin` is: the panel and the content script are separately
   * loaded bundles, so a designer can be on a page injected before this field existed.
   */
  branch?: string
}

/**
 * Which project a site belongs to, as `GET /extension/site/?origin=` answers it.
 *
 * NO `retryable`, unlike SubmitResult and AssetUploadResult. Those carry one because the
 * caller holds bytes it must not lose and has to decide whether pressing again is a retry or
 * a second paid run. This is a cheap read-only GET the panel repeats by itself on the next
 * repaint, so a retry flag would be a field nobody could act on.
 */
export type SiteResult =
  | {
      ok: true
      project_id: number
      project_name: string
      github_repo: string
      default_branch: string
    }
  // `not_connected` is the 404: no project THIS ACCOUNT can build to is claiming the origin.
  // Deliberately not "nobody has claimed it" — the endpoint conflates unclaimed with
  // not-visible-to-you, and the copy must never claim to know which.
  | { ok: false; error: string; detail: string }

/**
 * The branches a site's repository has, as `GET /extension/branches/?origin=&q=` answers it.
 * With a `q`, that is a SUBSTRING search over every branch in the repository.
 *
 * `truncated` MEANS THE LIST IS SHORT, NOT THAT IT IS WRONG. The endpoint pages and caps, so a
 * designer whose branch is missing has to be told the list was capped — otherwise the honest
 * conclusion from an incomplete list is that the branch is gone.
 *
 * A FAILURE IS NEVER AN EMPTY LIST. The endpoint can degrade honestly (no GitHub credential,
 * GitHub itself erroring) and every one of those is `ok: false`: "we could not read them" is a
 * claim about us, "there are none" is a claim about the repository, and the picker says the
 * one that is true. Same distinction `SiteResult` draws between a 404 and everything else.
 *
 * THREE FIELDS EXIST FOR THE FILTER, and each answers a question the panel cannot otherwise:
 *  - `query` — the server's echo of the `q` that produced this list. Two answers to two
 *    different filters are byte-indistinguishable by content, so without the echo the panel
 *    can only trust a generation counter, and a wrong render has nothing to blame.
 *  - `match` — WHICH QUESTION WAS ANSWERED: 'substring' (searched) or 'all' (the unfiltered
 *    page). Not a bool, and not inferable from `query`: a server that ignores `q` answers
 *    'all', and drawing that as a search result would list every branch as a match.
 *  - `total` — the EXACT number of matches in the whole repository, not a guess from a page
 *    boundary. It is what lets the picker say a true number; the sentence it replaced ("this
 *    repo has 300") was a loaded count wearing a repo total's clothes, reachable only because
 *    nothing on the wire could tell a capped page from a whole repo.
 * All three are re-read field by field like everything else here; an absent `query` is '', an
 * absent `match` is 'all' (which the panel reads as "this server did not search"), and an
 * absent `total` is 0.
 */
export type BranchesResult =
  | {
      ok: true
      branches: string[]
      default_branch: string
      truncated: boolean
      query: string
      match: string
      total: number
    }
  | { ok: false; error: string; detail: string }

/**
 * A crop's bytes, on their way to `/extension/builds/{build}/assets/{asset}/`.
 *
 * BASE64 ON THIS HOP ONLY. `chrome.runtime.sendMessage` serializes as JSON, so a
 * Uint8Array does not survive the crossing — it arrives as `{"0":137,"1":80,…}`. Base64 is
 * the compact JSON-safe spelling (a number array is roughly four times worse). It is
 * decoded back to bytes in the worker and the WIRE body is raw: the 33% inflation the
 * out-of-band design exists to avoid is inflation of the 1 MiB packet, and this hop is not
 * that packet and has no cap.
 *
 * The bytes go content -> worker. Nothing comes back but a verdict; the token never
 * crosses in either direction (bundleGuard.js enforces that on the emitted bundle).
 */
export type AssetUploadResult =
  | { ok: true; asset_id: string; bytes: number }
  | { ok: false; error: string; detail: string; retryable: boolean }

/**
 * One thing the backend disagreed with, on an otherwise ACCEPTED build.
 *
 * An unknown field, an unknown capture mode, a client below the envelope floor: all arrive
 * as warnings on a 202 rather than as a rejection, because a hard reject on an
 * auto-updating client that failed to auto-update is a designer who thinks the product is
 * broken. They were typed as `string[]` here and rendered nowhere, so every one of them was
 * discarded on arrival — a warning nobody sees is the same as no warning at all.
 */
export interface PacketWarning {
  code: string
  detail?: string
  /** Where in the packet, when it is about a specific place ('entries[3].mode'). */
  at?: string
}

export type SubmitResult =
  | { ok: true; build_id: string; warnings: PacketWarning[] }
  // `error` is a STABLE CODE for us; `detail` is the sentence for the designer, and is the
  // server's own words whenever the server had any. The panel shows `detail`.
  | { ok: false; error: string; detail: string; retryable: boolean }

export type AuthStatus = { signed_in: boolean; account?: string }

/**
 * What the worker holds for this tab, or null when it holds nothing yet.
 *
 * `branch` is the PENDING choice and is deliberately three-valued: a name means one is
 * armed, `''` means one was made and then spent by a build, and `null` means nobody has
 * answered the question on this tab. The page needs the last two apart to know whether a
 * restored draft's own site pointer is still worth reading.
 */
export type DraftLoadResult = { kind: 'draft-loaded'; draft: unknown; branch: string | null }

/**
 * A shelved crop coming back out of the worker.
 *
 * `data_base64` is absent when the bytes could not be kept — the quota is finite and a
 * designer with many marks will hit it. Absent is NOT the same as an empty string: it means
 * "this mark has lost its picture", which downgrades it from something we can ask about to
 * something we can only report, and the panel says so rather than letting it pass.
 */
export type CropLoadResult = {
  kind: 'crop-loaded'
  asset_id: string
  media_type?: string
  data_base64?: string
}

export type SignInResult = { kind: 'sign-in'; signed_in: boolean; account?: string; reason?: string }

/**
 * What the panel's DevTools card renders. Deliberately carries the readability tally on BOTH
 * the start and the capture reply: 31% of production stylesheets cannot be read, and telling a
 * designer that only after they have spent ten minutes in the Styles pane is telling them too
 * late (`capture/matchedRules.ts`, `devtools/readabilityReport.ts`).
 */
export type DevtoolsResult =
  | { kind: 'started'; message: string; cost: string | null; unreadable: number; total: number }
  | {
      kind: 'captured'
      /**
       * WHICH OF THE FOUR ANSWERS THIS IS. An empty diff resolves to one of three verdicts and
       * only one of them is "nothing changed" (`captureVerdict.ts`); two of the four are
       * failures the status line has to tint and steer out of. The panel used to receive the
       * prose and no way to tell the cases apart, so every capture printed in the default tone.
       */
      verdict: VerdictKind
      headline: string
      body: string
      action: string | null
      changes: number
      caveats: string[]
    }
  | { kind: 'discarded' }
  /** The answer to `devtools-state`. `captures` is zero until the first capture reads it. */
  | { kind: 'state'; recording: boolean; captures: number }
  | { kind: 'error'; error: string }

/**
 * Where one build got to, as the poll answers it.
 *
 * `run_id` and `project_id` are what `See the build ↗` needs, and both may legitimately be
 * absent: the run is created AFTER the 202 (so an immediate poll has none yet), and a build
 * dispatched down the arc's own celery fallback never has one at all. Absent is not an
 * error — it means "open the Workflows tab, no run selected", which is the honest link.
 */
export type BuildStatusResult =
  | {
      ok: true
      build_id: string
      status: string
      failure_reason: string
      project_id?: number
      run_id?: number
      /**
       * WHAT THE BUILD DID, which is a different question from whether it ran.
       *
       * A build whose every mark came back class C is `done`, with every workflow node
       * green — the arc skipped honestly, and skipping honestly is a successful run of it.
       * Without these three numbers the panel can only repeat the status, which is how a
       * designer ends up hunting for a pull request that was never opened.
       */
      changed?: number
      asked?: number
      skipped?: number
      /** The pull request the changes ended in. Empty until the runner opens it, and
       *  empty forever for a build that queued nothing. */
      pr_url?: string
      /**
       * The per-mark ledger (EVIDENCE_THROUGH_PLAN §4) — one row per mark, so the panel
       * can say WHICH mark changed and why one did not, not just how many. Absent when
       * the backend predates the ledger; absent is "not known", and the panel then
       * renders exactly what it rendered before the ledger existed.
       */
      marks?: BuildMarkStatus[]
      /**
       * The project runs on the LOCAL plane (a desktop project): its run lives in the
       * desktop app, so the web-app run link is the wrong door — the panel suppresses
       * the per-row ↗ and swaps the footer go-button for a desktop caption. Absent
       * (an older backend) means "not known" and the panel behaves exactly as before.
       */
      local?: boolean
    }
  | { ok: false; error: string; detail: string }

/**
 * One ledger row off the build-status poll. `outcome` is the ledger state — `pending`,
 * `placed`, `could_not_place`, `no_outcome` — plus the historical resolver-era decisions
 * (`applied`, `applied_flagged`, `asked`, `skipped`) old builds still hold. Every field is
 * a string and every field may be '': the row must render on whatever the server said.
 */
export interface BuildMarkStatus {
  /** The mark's entry_ref — stable, and the attribution key. */
  key: string
  /** How the mark was made: pick / region / measure / devtools_capture — or draw, from a
   *  build older than 2026-10-13. */
  mode: string
  /** The designer's own note, or the mark described (~80 chars, server-truncated). */
  label: string
  outcome: string
  /** Why, when the outcome carries a why ("could not place — …"). */
  reason: string
  /** The commit that carries this mark's change, once one does. */
  commit: string
}

export type WorkerResponse =
  | SubmitResult
  | AuthStatus
  | ViewportShot
  | AssetUploadResult
  | DraftLoadResult
  | CropLoadResult
  | SignInResult
  | BuildStatusResult
  | SiteResult
  | BranchesResult
  | ProjectsResult
  | AttachOriginResult
  | { ok: true; kept?: boolean }
