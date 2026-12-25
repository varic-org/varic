// THE CONNECTED LIST, grouped by what USES each row: Used by varic / Sources / Databases — and
// one door per group, under its rows.
//
// Three real headings — an <h2> inside a <section aria-labelledby> — and no grid on the
// page: each group offers exactly the thing that goes in it. Used by varic's doors are its
// fixed slots; Databases has one button; Sources has two — the same form by a pasted
// address, or through Browse, the list of servers the engine's registry serves. Nothing
// else here is clickable. A row sits under the thing that spends it, decided by `groupOf`
// and never by hand.
//
// EVERY WORD ON THIS SCREEN COMES FROM `groups.ts`, the one leaf allowed to name the
// protocol; this file is on `mcp_word.test.mjs`'s forbidden list and holds no copy of its own.
import { useEffect, useRef, useState } from 'react'
import { Box, Button, Flex, Heading, Text } from '@varic/ui'
import type { Connection } from '../../../services/connectionTypes'
import { accessHere } from '../../../utils/connectionAccess'
import { AccessDialog } from './AccessDialog'
import { DOORS, GROUP_COPY, GROUP_ORDER } from './groups'
import type { Group } from './groups'
import { ConnectionsList } from './ConnectionsList'
import type { RowHandlers } from './ConnectionsList'
import { IdentitySection } from './IdentitySection'
import type { IdentitySectionProps } from './IdentitySection'

export interface ConnectionGroupsProps {
  /** The project these rows belong to. Said ONCE, at the top, and never on a row. */
  projectName: string
  rows: Record<Group, Connection[]>
  /** The first list response has arrived. Until it has, the empty lines stay off — "None
   *  yet" over a list that has not answered is a lie for the length of a round trip. */
  loaded: boolean
  /** The list failed to load. NOT the same as an empty project — drawing it as one is what
   *  invited a user to add a duplicate of a row that is already there. */
  unavailable: boolean
  identity: Omit<IdentitySectionProps, 'rows' | 'list'>
  list: RowHandlers
  /** The doors: Sources' two, Databases' one. */
  onAddSource: () => void
  onBrowseSources: () => void
  onAddDatabase: () => void
}

export function ConnectionGroups({
  projectName, rows, loaded, unavailable, identity, list, onAddSource,
  onBrowseSources, onAddDatabase,
}: ConnectionGroupsProps) {
  const doors = DOORS
  // Who can use a connection is decided in one dialog, opened from a row's menu. Only where
  // there is a team to choose from: on this computer no row says or offers anything of it.
  const [accessFor, setAccessFor] = useState<Connection | null>(null)
  const showsAccess = accessHere()
  const handlers: RowHandlers = showsAccess ? { ...list, onAccess: setAccessFor } : list
  // `?section=<group>` (an agent's "Manage sources" names `sources`): the page opens on that group.
  const groups = useRef<Partial<Record<Group, HTMLElement | null>>>({})
  const to = loaded ? identity.section : undefined
  useEffect(() => { if (to) groups.current[to as Group]?.scrollIntoView({ block: 'start' }) }, [to])
  const body = (g: Group) => {
    if (g === 'varic') return <IdentitySection {...identity} rows={rows.varic} list={handlers} />
    const copy = GROUP_COPY[g]
    return (
      <>
        <ConnectionsList rows={rows[g]} {...handlers} />
        {doors[g] === 'door' && loaded && !unavailable && rows[g].length === 0 && (
          <Text textStyle="bodySmall" color="fg.muted">{copy.empty}</Text>
        )}
        {doors[g] === 'door' && (
          /* ONE BUTTON, THEN A LINK. The door is the way in that always works — any server,
             any engine — so it is the only thing here drawn as a button. Browse is the
             shortcut for the few we know, and a second outline button beside the first read
             as two equal choices to make before either could be understood.
             `align="baseline"` so the joiner sits on the button's text, not its box. */
          <Flex gap="10px" mt="12px" wrap="wrap" align="baseline">
            <Button variant="outline" size="sm" disabled={unavailable}
              onClick={g === 'sources' ? onAddSource : onAddDatabase}>
              {copy.door}
            </Button>
            {copy.browse && (
              <>
                <Text textStyle="caption" color="fg.muted">{copy.joiner}</Text>
                <Button variant="link" size="sm" disabled={unavailable} onClick={onBrowseSources}>
                  {copy.browse}
                </Button>
              </>
            )}
          </Flex>
        )}
      </>
    )
  }

  return (
    <>
      {/* SAID ONCE, HERE, and never on a row. Eleven rows repeating one fact is noise — and a
          per-row scope label would invite making it real, which means a nullable
          `Connection.project`: every reader touched, and what project deletion cascades on
          changes on the local plane, where the cascade is derived from `project_id`. */}
      <Text textStyle="caption" color="fg.muted" mb="20px" display="block">
        Everything here belongs to {projectName}.
      </Text>
      {GROUP_ORDER.map((g, i) => (
        <Box key={g} as="section" ref={(el: HTMLElement | null) => { groups.current[g] = el }} aria-labelledby={`connections-${g}`}
          mt={i ? '32px' : undefined}>
          <Heading level={2} id={`connections-${g}`} textStyle="label" color="fg.muted" mb="4px">
            {GROUP_COPY[g].heading}
          </Heading>
          <Text textStyle="caption" color="fg.muted" mb="12px" display="block">{GROUP_COPY[g].line}</Text>
          {body(g)}
        </Box>
      ))}
      {accessFor && (
        <AccessDialog row={accessFor} workspaceId={identity.workspaceId ?? null}
          onClose={() => setAccessFor(null)} onChanged={list.onChanged} />
      )}
    </>
  )
}
