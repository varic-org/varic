// The parameter shape the four form modules and inspectorApply share.
//
// A types-only leaf: it imports types and nothing else from the family, so the five
// modules that read it cannot become circular. It is the form state (spread in from
// inspectorState) plus the palette helpers and the per-type flags the single-file
// component computed once and every branch below then used.

import type { ReactNode } from 'react'
import type { CodeHostRepo } from '../../../services/codeHostTypes'
import type { Connection as Conn } from '../../../services/connectionService'
import type { ModelEntry } from '../../../services/devtoolsService'
import type { Skill } from '../../../services/skillService'
import type { ToolRow } from '../../../services/workflowService'
import type { ProviderConnect } from '../../../components/ConnectProvider'
import type { CanvasPalette } from './workflowCanvas'
import type { RefOpt } from './workflowShapes'
import type { InspectorForm } from './inspectorState'
import type { NodeStep, SecProps } from './inspectorMeta'
import type { ConnectionsStatus } from './sourcesMode'

interface InspectorCtx extends InspectorForm {
  /** Non-null: the `if (!step)` early return happens before this is built. */
  step: NodeStep
  pal: CanvasPalette
  note: (c: ReactNode, green?: boolean) => ReactNode
  help: (c: ReactNode, mt?: string) => ReactNode
  /** The section wrapper's props: spread on every top-level Box of a form. */
  sec: SecProps
  flabel: (t: string) => ReactNode
  lref: (t: string, refs: RefOpt[], onPick: (token: string) => void) => ReactNode
  dirtify: <T>(setter: (v: T) => void) => (v: T) => void
  skills: Skill[]
  repeatTargets: RefOpt[]
  feeders: string[]
  tools: ToolRow[]
  refs: RefOpt[]
  models: ModelEntry[]
  connectedProviders: string[] | undefined
  projectId: number
  connect?: ProviderConnect
  isLocal: boolean
  onManageSkills: () => void
  onApply: (id: string, patch: { label?: string; sub?: string; cfg?: Record<string, string> }) => void
  /** Every connection the builder fetched, and whether that fetch has answered — the
      Sources field derives its own rows (a source is a connection with an address). */
  connections: Conn[]
  connectionsStatus: ConnectionsStatus
  dbConns: Conn[]
  /** The database the step points at, when this person may not use it. */
  closedDb: Conn | null
  ghConns: Conn[]
  /** What the workspace's GitHub reaches; empty when it is not connected. */
  ghRepos: CodeHostRepo[]
  /** The workspace's GitHub has not answered yet. */
  ghLoading: boolean
  /** The project's repo (`Project.github_repo`); '' while unknown. */
  projectRepo: string
  actIntg: string
  actCap: string
  isGithubComment: boolean
  isGithubRead: boolean
  readIsDiff: boolean
  runsWithoutForm: boolean
  agentRunnableRuntimes: string[]
  addOption: () => void
  removeOption: (i: number) => void
  startEdit: (i: number) => void
  commitEdit: () => void
  runGenerate: () => Promise<void>
}

export type { InspectorCtx }
