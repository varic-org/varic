/** Workflow canvas core: the node taxonomy, the colour-mode palette, and the
 *  React-Flow node shape. Split out of WorkflowsTab.tsx — every other workflow
 *  module depends on this one, and it depends only on the leaf inspectorOptions.
 */
import { useColorMode } from '@varic/ui'
import type { Node, Edge } from '@xyflow/react'
import { DEFAULT_COMPARATOR, DEFAULT_OP } from './inspectorOptions'


// ─── node taxonomy: presets (the palette) ─────────────────────────────────────
export type NType = 'trigger' | 'read' | 'query' | 'action' | 'dest' | 'agent' | 'llm' | 'gate' | 'loop' | 'loop_end' | 'branch' | 'launch_run' | 'transform' | 'condition' | 'resolve_marks' | 'queue_changes' | 'ask_questions' | 'report_build' | 'await_tickets' | 'create_issue'

export interface Preset { t: NType; ic: string; label: string; sub?: string; g: string; cfg?: Record<string, string> }

export const PRESETS: Record<string, Preset> = {
  prdiff: { t: 'read', ic: '👁', label: 'Fetch PR diff', sub: 'GitHub · pr.diff', g: '🐙 GitHub' },
  fetchprcomments: { t: 'read', ic: '👁', label: 'Fetch review comments', sub: 'GitHub · pr.comments', g: '🐙 GitHub' },
  repofile: { t: 'read', ic: '👁', label: 'Read repo file', sub: 'GitHub · repo', g: '🐙 GitHub' },
  postcomment: { t: 'action', ic: '💬', label: 'Post review comments', sub: 'GitHub · post_comment', g: '🐙 GitHub' },
  reply: { t: 'action', ic: '↩', label: 'Reply to comment', sub: 'GitHub · reply_comment', g: '🐙 GitHub' },
  landfix: { t: 'action', ic: '🐙', label: 'Land fix on PR', sub: 'GitHub · land_fix', g: '🐙 GitHub' },
  dbquery: { t: 'query', ic: '🗄', label: 'Query database', sub: 'Database · returns rows', g: '🗄 Database' },
  dbreset: { t: 'dest', ic: '⚠', label: 'Reset DB row', sub: 'Database · reset_row · destructive', g: '🗄 Database' },
  // An `agent` preset carries NO cfg — `presetNode` builds every one of them from
  // (kind, icon, label, sub) alone, so two agent presets differ only in the words on
  // the card. AgentExec picks reviewer-vs-free-form from the INPUT SHAPE (a pr.diff
  // upstream), never the label. So one generic Agent + the review journey is the
  // whole honest set: 'Diagnose'/'Triage the alert' described log/alert flows that
  // can no longer be built, and 'Fix the code · runner edit+test' promised runner
  // work an agent node cannot do — that is 'Coding agent' (launch_run) below.
  agent: { t: 'agent', ic: '🧠', label: 'Agent', sub: 'LLM + tools + loop', g: '🧠 AI' },
  launchrun: { t: 'launch_run', ic: '🤖', label: 'Coding agent', sub: 'agent · objective → PR', g: '🧠 AI' },
  // DRAGGABLE, like every other node type. A node the product ships but a customer cannot
  // build for themselves is a private extension of the graph language wearing the same
  // clothes as the public one.
  awaittickets: { t: 'await_tickets', ic: '🔗', label: 'Wait for tickets', sub: 'agent · tickets → PR', g: '🧠 AI' },
  // Files a finding in the workspace's tracker (or comments it on the issue Varic filed for
  // the same fingerprint) and publishes `key` for a Coding agent to implement.
  createissue: { t: 'create_issue', ic: '🎫', label: 'Create ticket', sub: 'tracker · finding → ticket', g: '🧠 AI' },
  classify: { t: 'llm', ic: '⚖', label: 'Classify', sub: 'one-shot LLM', g: '🧠 AI' },
  // No 'Branch' step: branching is expressed by giving a Classify node its outcomes,
  // which puts a labelled edge per outcome on the canvas. The `branch` NODE was a
  // second way to say the same thing that no workflow used, and the run engine
  // registers it as PassthroughExec ("not executable yet") — it routed nothing. The
  // node TYPE stays supported so any graph already holding one still loads.
  // Shaping data and deciding a branch used to cost a MODEL CALL each: the only way to
  // sort a list on this canvas was to ask an LLM to sort it and hope, and the only way
  // to ask "is this list empty" was a Classify node. Deterministic questions deserve
  // deterministic answers, and they should be free.
  //
  // ONE transform preset with the operation in config, never a Dedupe node plus a Filter
  // node plus a Sort node — the same lesson the Agent preset above already records.
  // Both carry the operation their inspector opens on: a step added and never opened
  // must run what the inspector says it will, not fail for want of an `op`.
  transform: { t: 'transform', ic: '⚙', label: 'Transform', sub: 'dedupe · filter · sort · count', g: '⚙ Control', cfg: { op: DEFAULT_OP } },
  condition: { t: 'condition', ic: '◆', label: 'Only if…', sub: 'check a value — no model', g: '⚙ Control', cfg: { is: DEFAULT_COMPARATOR } },
  loop: { t: 'loop', ic: '⟲', label: 'For-each loop', g: '⚙ Control' },
  gate: { t: 'gate', ic: '🧑‍⚖️', label: 'Human gate', sub: 'approve before acting', g: '⚙ Control' },
  // The Pointer steps. They carry NO cfg on purpose: each one finds its build from the
  // step before it (every one returns `build_id`, and `input` auto-binds to the whole
  // upstream output), so dragging these out in a chain just works. That is the whole
  // reason they are palette entries and not one bespoke node.
  //
  // 'Ask about the rest' (ask_questions) WAS here and is gone (POINTER_REBUILD_PLAN §5.1),
  // and 'Find the code' (resolve_marks) followed it on 2026-08-27 (EVIDENCE_THROUGH_PLAN
  // §2-3): the server-side resolver is deleted whole — the coding agent resolves, riding
  // the evidence objective Queue writes — so a resolve node would be a second, weaker
  // judge deciding whether the stronger agent may run. Both stay in NType and in the
  // style maps below so a graph saved with them still RENDERS — they just cannot be added
  // any more. A palette entry for a node that does nothing is worse than either state: it
  // reads as a feature and silently is not one.
  queuechanges: { t: 'queue_changes', ic: '🧾', label: 'Queue the changes', sub: 'evidence → one coding run', g: '🎯 Pointer' },
  auditbody: { t: 'report_build', ic: '📝', label: 'Write the audit body', sub: 'PR description', g: '🎯 Pointer' },
}

// palette group → backend integration id; groups absent here (AI, Control) are always runnable
export const GROUP_INTEGRATION: Record<string, string> = {
  '🐙 GitHub': 'github', '🗄 Database': 'database',
}
// What KIND of step this is, said in words on the card. The icon alone could not carry it:
// `agent`, `Classify`, `For-each` and `End loop` all render 🧠 in the same purple, so four
// different steps looked like one. Full words rather than short tags — the palette and the
// inspector already call them these, and a card that says XFRM invents vocabulary that
// appears nowhere else in the product.
export const TYPE_WORD: Record<NType, string> = {
  trigger: 'TRIGGER', read: 'READ', query: 'QUERY', action: 'ACTION', dest: 'DESTRUCTIVE',
  agent: 'AGENT', llm: 'CLASSIFY', gate: 'GATE', branch: 'BRANCH', loop: 'FOR-EACH',
  loop_end: 'END LOOP', launch_run: 'CODING AGENT', transform: 'TRANSFORM', condition: 'CONDITION',
  // The extension's Build arc. Two RETIRED words, not one: `ask_questions` died on
  // 2026-08-25 (POINTER_REBUILD_PLAN §5.1) and `resolve_marks` on 2026-08-27
  // (EVIDENCE_THROUGH_PLAN §2-3) — the coding agent resolves now. Both types survive
  // here so a saved graph still renders its cards.
  resolve_marks: 'RETIRED', queue_changes: 'QUEUE', ask_questions: 'RETIRED', report_build: 'REPORT',
  await_tickets: 'WAIT FOR TICKETS', create_issue: 'CREATE TICKET',
}
export const KIND_ICON: Record<NType, string> = {
  trigger: '⏰', read: '👁', query: '🔎', action: '✈', dest: '⚠', agent: '🧠', llm: '⚖', gate: '🧑‍⚖️', branch: '◇', loop: '⟲', loop_end: '⊟', launch_run: '🤖',
  transform: '⚙', condition: '◆', resolve_marks: '🎯', queue_changes: '🧾', await_tickets: '🔗',
  ask_questions: '❓', report_build: '📝', create_issue: '🎫',
}

// ─── color-mode-aware canvas palette ──────────────────────────────────────────
// Semantic tokens (bg.surface/#EDEEF0, fg.default/#111214, …) DON'T match today's
// hardcoded light hex, so using them would visibly restyle light mode. To keep
// light byte-identical AND make dark legible, every canvas colour is mode-picked
// here: `l` = exactly today's value, `d` = a designed dark variant (same hue).
export type NodeStyle = { head: string; text: string; bb: string; border?: string }
export type CanvasPalette = {
  typeStyle: Record<NType, NodeStyle>
  tint: (t: NType) => string
  outcomeColor: (i: number) => string
  runStatusColor: Record<string, string>
  surface: string       // card / panel body (#fff)
  surfaceInset: string  // gate box (#fcfcfd)
  cronBg: string        // cron sub-panel (#f7f8fa)
  text: string          // near-black body text (#1c2024)
  muted: string         // secondary text (#9aa1ac)
  muted2: string        // darker secondary text (#6b7280)
  border: string        // panel border (#e3e6ea)
  rowBorder: string     // divider (#f1f1f4)
  chipBg: string        // neutral chip bg (#f4f6f8)
  chipBg2: string       // edge-label chip bg (#eef2f7)
  hover: string         // row hover (#f4f6f8)
  handle: string        // react-flow handle / edge stroke (#b9bfc8)
  bgDots: string        // canvas dot grid (#e7eaef)
  accent: string        // selected / +buttons (#1f6feb)
  accentHover: string   // +button hover (#1a5fd0)
  onAccent: string      // text on accent (#fff)
  purpleText: string    // loop-band / purple accents (#7c3aed)
  purpleFaint: string   // loop-band dashed border (#c9b6f5)
  purpleMid: string     // faint purple text (#9c7fd6)
  bandBg: string        // loop band fill (#7c3aed0a)
  bandLabelBg: string   // loop band label bg (#f5f0ff)
  bandLabelBorder: string // loop band label border (#dcc9fb)
  dangerText: string    // #dc2626
  errorText: string     // #b42318 (deeper red used for error copy)
  dangerBg: string      // #fdeaea
  dangerBorder: string  // #f3c9c9
  successText: string   // #15803d
  noteGreenText: string // #236e3b (note-box green copy)
  successBg: string     // #effaf1
  successBorder: string // #bfe6c9
  warnText: string      // #b7791f
  warnBg: string        // #fdf6e9
  warnBorder: string    // #f0debb
  dark: boolean
  maskColor?: string    // react-flow minimap mask; undefined in light = RF default
}
export function useCanvasPalette(): CanvasPalette {
  const dark = useColorMode().colorMode === 'dark'
  const p = <T,>(l: T, d: T): T => (dark ? d : l)
  const typeStyle: Record<NType, NodeStyle> = {
    trigger: p<NodeStyle>({ head: '#0f1722', text: '#fff', bb: '#0f1722', border: '#0f1722' }, { head: '#0f1722', text: '#e8ecf3', bb: '#39404c', border: '#39404c' }),
    read: p<NodeStyle>({ head: '#eff5ff', text: '#2563eb', bb: '#bcd4fb' }, { head: '#152238', text: '#7fb0ff', bb: '#2e4770' }),
    query: p<NodeStyle>({ head: '#eff5ff', text: '#2563eb', bb: '#bcd4fb' }, { head: '#152238', text: '#7fb0ff', bb: '#2e4770' }),
    agent: p<NodeStyle>({ head: '#f5f0ff', text: '#7c3aed', bb: '#dcc9fb' }, { head: '#231a3a', text: '#b79bff', bb: '#453563' }),
    llm: p<NodeStyle>({ head: '#f5f0ff', text: '#7c3aed', bb: '#dcc9fb' }, { head: '#231a3a', text: '#b79bff', bb: '#453563' }),
    action: p<NodeStyle>({ head: '#fdf6e9', text: '#b7791f', bb: '#f0debb' }, { head: '#2a2210', text: '#e0b35a', bb: '#54451f' }),
    dest: p<NodeStyle>({ head: '#fdeaea', text: '#dc2626', bb: '#f3c9c9' }, { head: '#2e1414', text: '#f28b8b', bb: '#5a2b2b' }),
    gate: p<NodeStyle>({ head: '#effaf1', text: '#15803d', bb: '#bfe6c9' }, { head: '#122a1c', text: '#5fc27f', bb: '#26502f' }),
    loop: p<NodeStyle>({ head: '#f5f0ff', text: '#7c3aed', bb: '#dcc9fb' }, { head: '#231a3a', text: '#b79bff', bb: '#453563' }),
    loop_end: p<NodeStyle>({ head: '#f5f0ff', text: '#7c3aed', bb: '#dcc9fb' }, { head: '#231a3a', text: '#b79bff', bb: '#453563' }),
    branch: p<NodeStyle>({ head: '#ecfbff', text: '#0891b2', bb: '#bae6f0' }, { head: '#0e2830', text: '#4bc6de', bb: '#1f4d59' }),
    // Deliberately NOT AI purple: a transform and a condition cost nothing and cannot be
    // wrong about the data. Colouring them like the model steps would hide the one thing
    // worth seeing at a glance on a metered plane — which steps call a model.
    condition: p<NodeStyle>({ head: '#ecfbff', text: '#0891b2', bb: '#bae6f0' }, { head: '#0e2830', text: '#4bc6de', bb: '#1f4d59' }),
    transform: p<NodeStyle>({ head: '#f2f4f7', text: '#475467', bb: '#d7dbe2' }, { head: '#1d2129', text: '#a9b2c2', bb: '#39404c' }),
    // launch_run performs real external work (code → PR) — action amber, not AI purple
    launch_run: p<NodeStyle>({ head: '#fdf6e9', text: '#b7791f', bb: '#f0debb' }, { head: '#2a2210', text: '#e0b35a', bb: '#54451f' }),
    // Same amber as launch_run: it waits on the same runner and ends in the same PR.
    await_tickets: p<NodeStyle>({ head: '#fdf6e9', text: '#b7791f', bb: '#f0debb' }, { head: '#2a2210', text: '#e0b35a', bb: '#54451f' }),
    // Same amber as launch_run, and for the same reason: it ends in queued tickets and a
    // pull request. It is not an AI step on this canvas even though a model runs inside it,
    // because nothing about that model is configurable from here.
    resolve_marks: p<NodeStyle>({ head: '#fdf6e9', text: '#b7791f', bb: '#f0debb' }, { head: '#2a2210', text: '#e0b35a', bb: '#54451f' }),
    queue_changes: p<NodeStyle>({ head: '#fdf6e9', text: '#b7791f', bb: '#f0debb' }, { head: '#2a2210', text: '#e0b35a', bb: '#54451f' }),
    // Asking is the one step that talks to a HUMAN, so it reads as a gate does — even
    // though it never parks the run, which is the whole reason it is not a gate.
    ask_questions: p<NodeStyle>({ head: '#effaf1', text: '#15803d', bb: '#bfe6c9' }, { head: '#122a1c', text: '#5fc27f', bb: '#26502f' }),
    report_build: p<NodeStyle>({ head: '#f2f4f7', text: '#4a5568', bb: '#dfe3e8' }, { head: '#22262e', text: '#aab3c0', bb: '#3c424c' }),
    // Writes to the tracker, like an action does: action amber.
    create_issue: p<NodeStyle>({ head: '#fdf6e9', text: '#b7791f', bb: '#f0debb' }, { head: '#2a2210', text: '#e0b35a', bb: '#54451f' }),
  }
  const tintLight: Record<NType, string> = {
    read: '#eff5ff', query: '#eff5ff', action: '#fdf6e9', dest: '#fdeaea', agent: '#f5f0ff',
    llm: '#f5f0ff', gate: '#effaf1', branch: '#ecfbff', loop: '#7c3aed14', loop_end: '#7c3aed14', trigger: '#0f17221a', launch_run: '#fdf6e9', await_tickets: '#fdf6e9',
    condition: '#ecfbff', transform: '#f2f4f7', resolve_marks: '#fdf6e9',
    queue_changes: '#fdf6e9', ask_questions: '#effaf1', report_build: '#f2f4f7', create_issue: '#fdf6e9',
  }
  return {
    typeStyle,
    tint: (t: NType) => (dark ? typeStyle[t]?.head ?? '#242830' : (tintLight[t] ?? '#f4f6f8')),
    outcomeColor: (i: number) => (dark
      ? ['#b79bff', '#f28b8b', '#e0b35a', '#5fc27f', '#7fb0ff', '#4bc6de', '#f28bc4'][i % 7]
      : ['#7c3aed', '#dc2626', '#b7791f', '#15803d', '#2563eb', '#0891b2', '#db2777'][i % 7]),
    runStatusColor: {
      pending: p('#6b7280', '#8b95a3'), running: p('#2563eb', '#7fb0ff'), awaiting_approval: p('#b7791f', '#e0b35a'),
      done: p('#15803d', '#5fc27f'), handled: p('#b7791f', '#e0b35a'), failed: p('#dc2626', '#f28b8b'),
      skipped: p('#9ca3af', '#6b7280'), rejected: p('#6b7280', '#8b95a3'), cancelled: p('#6b7280', '#8b95a3'),
    },
    surface: p('#fff', '#181B1E'),
    surfaceInset: p('#fcfcfd', '#13161A'),
    cronBg: p('#f7f8fa', '#13161A'),
    text: p('#1c2024', '#E4E6E9'),
    muted: p('#9aa1ac', '#7C8390'),
    muted2: p('#6b7280', '#9098a6'),
    border: p('#e3e6ea', '#2B2F35'),
    rowBorder: p('#f1f1f4', '#222629'),
    chipBg: p('#f4f6f8', '#222629'),
    chipBg2: p('#eef2f7', '#222629'),
    hover: p('#f4f6f8', '#232830'),
    handle: p('#b9bfc8', '#4a515c'),
    bgDots: p('#e7eaef', '#2b3039'),
    accent: p('#1f6feb', '#4d94ff'),
    accentHover: p('#1a5fd0', '#6ba8ff'),
    onAccent: '#fff',
    purpleText: p('#7c3aed', '#b79bff'),
    purpleFaint: p('#c9b6f5', '#6b5a8f'),
    purpleMid: p('#9c7fd6', '#8f78c4'),
    bandBg: p('#7c3aed0a', '#b79bff14'),
    bandLabelBg: p('#f5f0ff', '#231a3a'),
    bandLabelBorder: p('#dcc9fb', '#453563'),
    dangerText: p('#dc2626', '#f28b8b'),
    errorText: p('#b42318', '#f0a0a0'),
    dangerBg: p('#fdeaea', '#2e1414'),
    dangerBorder: p('#f3c9c9', '#5a2b2b'),
    successText: p('#15803d', '#5fc27f'),
    noteGreenText: p('#236e3b', '#6fce8e'),
    successBg: p('#effaf1', '#122a1c'),
    successBorder: p('#bfe6c9', '#26502f'),
    warnText: p('#b7791f', '#e0b35a'),
    warnBg: p('#fdf6e9', '#2a2210'),
    warnBorder: p('#f0debb', '#54451f'),
    dark,
    maskColor: dark ? 'rgb(15,17,19,0.6)' : undefined,
  }
}

export const MONO = '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace'
export const parseList = (s?: string): string[] => { try { return s ? JSON.parse(s) : [] } catch { return [] } }
// outcomes that turn a classify node into a multi-output decision node; a coding
// node set to continue-on-failure grows a fixed ✓/✗ pair ('failure' = the ✗ port,
// its id is the reserved edge branch label the engine routes on). A per-item
// classify (cfg `items` bound) can run SEVERAL lanes in one execution — the
// engine fans out on its `branches` output; the ports are the same options.
export const nodeOutcomes = (data: { kind: NType; cfg?: Record<string, string> }) =>
  // A condition is the decision shape the canvas already has — two labelled outputs and
  // one edge each. Reusing it means no new routing, no new vocabulary to learn, and the
  // difference from Classify is only that nothing is asked of a model.
  data.kind === 'condition' ? ['yes', 'no']
  : data.kind === 'llm' ? parseList(data.cfg?.options)
  : data.kind === 'launch_run' && data.cfg?.on_failure === 'continue' ? ['✓', 'failure']
  : []
// MEASURED at scale 1, not estimated: 70 for a plain card, 89 for a two-outcome one. Dagre,
// the loop bands and the free-slot search all size nodes through here, so a number that
// drifts from what renders spaces the graph wrong — and the previous constants were ~5px
// out, which `nodesep` had been quietly absorbing.
export const nodeHeight = (data: { kind: NType; cfg?: Record<string, string> }) => { const o = nodeOutcomes(data); return o.length ? 39 + o.length * 25 : 70 }

// ─── the React-Flow node data + custom node ───────────────────────────────────
export interface StageData extends Record<string, unknown> {
  kind: NType; ic: string; label: string; sub?: string; cfg?: Record<string, string>
  /** Links out of this step that will not resolve — derived, never persisted. */
  problems?: string[]
}
export type StageNodeT = Node<StageData, 'stage'>

// the outcome an edge belongs to — sourceHandle is canonical but not always set
// (e.g. older edges, edges built straight from a persisted label), so fall back.
export const edgeBranch = (e: Edge): string | undefined => (e.sourceHandle ?? (e.label as string | undefined)) || undefined
