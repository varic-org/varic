// The Sources selection: where it comes from, where it goes, and what rides the send.
//
// `null` is not "nothing selected" — it is "nobody has narrowed this conversation", which
// means EVERY source and database, including one connected tomorrow. That distinction is
// the whole reason the state is nullable: a conversation that stored the ids it happened
// to see on Tuesday would silently exclude Wednesday's connection, and the difference would
// only surface months later in an answer nobody was watching. It is the rule the agent node's
// "use every source" radio holds (WorkflowsTab/sourcesMode.ts) and the one
// `credentials_core.sources.selected_ids` reads on both planes.
//
// So the wire carries `sources` ONLY once someone has narrowed it — the absent-key
// discipline effort, thinking and mode already follow. Absent = every row the picker lists
// (sources and databases); `[]` = none.
//
// A STORED ID CAN OUTLIVE ITS ROW (deleted in Integrations, or a database switched off).
// Once the list is known, what is counted, toggled and sent is `listedOnly` — never the raw
// stored list, which would 400 every send on an id the picker cannot show to be unticked.

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { connectionService } from '../../../services/connectionService'
import { devtoolsService } from '../../../services'
import type { Connection } from '../../../services/connectionTypes'
import { chatSources, defaultSelection, listedOnly, projectSources } from './chatSources'
import type { MicProps } from './types'
import type { ChatProjectRow, ChatScope } from '../../../services/devtoolsService'

interface SourcesStateArgs {
  scope: ChatScope
  conversationId: string | null
  conversations: MicProps['conversations']
}

function useChatSources({ scope, conversationId, conversations }: SourcesStateArgs) {
  // `null` until the list lands. `[]` is a claim — "this project has connected nothing" —
  // and the picker sells against it, so it must not be what a pending request looks like.
  const [connections, setConnections] = useState<Connection[] | null>(null)
  const [narrowed, setNarrowed] = useState<string[] | null>(null)

  // The scope on screen: an answer for another one (a project left behind) is dropped.
  const shown = useRef(scope)
  shown.current = scope
  const load = useCallback(() => (
    // A workspace chat lists the workspace's connections; a project's, its own and the workspace's.
    connectionService.list(scope)
      .then((rows): Connection[] | null => {
        if (shown.current !== scope) return null
        setConnections(rows)
        return rows
      })
      // A failed list leaves the picker unmounted rather than claiming this project has
      // nothing connected — and leaves a stored narrowing unpruned, so the turn still
      // runs on exactly what the conversation chose.
      .catch(() => null)
  ), [scope])
  /** Read the connections again; the rows they make, or null when the read failed. */
  const reload = useCallback(() => load().then(rows => rows && chatSources(rows)), [load])
  useEffect(() => { setConnections(null); void load() }, [load])

  // The workspace's other projects (`chat_projects`): code chat reads directly. `null` until
  // known; a failed read offers none and keeps any ticked project id (`listedOnly`).
  const [projects, setProjects] = useState<ChatProjectRow[] | null>(null)
  useEffect(() => {
    let live = true
    setProjects(null)
    devtoolsService.chatProjects(scope).then(
      out => { if (live) setProjects(out.projects) },
      () => {},
    )
    return () => { live = false }
  }, [scope])

  // Projects first, then the integrations, GitHub last (`chatSources` sorts it there).
  const sources = useMemo(
    () => connections && [
      ...projectSources(projects ?? []),
      ...chatSources(connections),
    ],
    [connections, projects],
  )

  // Read through refs: hydration keys on the CONVERSATION CHANGING, never on the list
  // refreshing. `refreshConversations` mints new summary objects after every turn, and an
  // effect that also watched those would reset the picker under the user mid-conversation.
  const conversationsRef = useRef(conversations)
  conversationsRef.current = conversations
  const narrowedRef = useRef(narrowed)
  narrowedRef.current = narrowed
  const prevIdRef = useRef<string | null>(null)

  useEffect(() => {
    const was = prevIdRef.current
    prevIdRef.current = conversationId
    // A new chat's first turn just got its server id. The narrowing was made HERE, so it
    // is WRITTEN to the fresh row — reading back a row that cannot yet carry it would
    // throw the choice away at the exact moment it was used.
    if (was === null && conversationId && narrowedRef.current) {
      devtoolsService.setConversationSources(conversationId, narrowedRef.current, scope).catch(() => {})
      return
    }
    const stored = conversationId
      ? conversationsRef.current.find(c => c.id === conversationId)?.sources
      : null
    setNarrowed(stored ? [...stored] : null)
  }, [conversationId, scope])

  const kept = useMemo(
    () => listedOnly(narrowed, sources, projects !== null),
    [narrowed, sources, projects],
  )
  const selected = kept ?? defaultSelection(connections ?? [], projects ?? [])

  const setSelected = useCallback((ids: string[]) => {
    setNarrowed(ids)
    if (conversationId) devtoolsService.setConversationSources(conversationId, ids, scope).catch(() => {})
  }, [conversationId, scope])

  return { sources, selected, setSelected, sentSources: kept ?? undefined, reload }
}

export { useChatSources }
