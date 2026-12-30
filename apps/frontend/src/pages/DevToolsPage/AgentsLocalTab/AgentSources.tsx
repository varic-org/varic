// The Sources card's body (R777): one row per connected source of the agent's project (its
// workspace's, with no project), each ticked or not, at Read only or Read and write. A database is
// always Read only, so its row shows that in place of the select.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Checkbox, Flex, OptionSelect, Skeleton, Text, VendorMark } from '@varic/ui'
import { agentsLocalService } from '../../../services/agentsLocalService'
import type { AgentScope, AgentSources as Setting, SourceRow } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { limitedHere } from '../../../utils/connectionAccess'
import { scopeKey } from './agentScope'
import {
  ACCESS, DATABASE_ACCESS, DATABASE_TAG, EMPTY_BODY, EMPTY_HEADLINE, FAILED, FIX, LATER_LOCKED, LATER_OFF, LATER_ON,
  LATER_TURNED_OFF, READ_NOTE, WRITE_NOTE, accessOf, includeLater, laterLocked, problemLine, quietLine, setAccess, sourcesHref, tick, ticked,
} from './sourceAccess'
import type { Access } from './sourceAccess'

interface Props {
  scope: AgentScope
  /** An existing agent's card: it must be one this person may open. */
  agentId?: number
  value: Setting
  disabled: boolean
  onChange: (value: Setting) => void
}

export function AgentSources({ scope, agentId, value, disabled, onChange }: Props) {
  const navigate = useNavigate()
  const [rows, setRows] = useState<SourceRow[] | null>(null)
  const [failed, setFailed] = useState('')
  const [said, setSaid] = useState('')
  const where = scopeKey(scope)

  useEffect(() => {
    let live = true
    setRows(null)
    setFailed('')
    agentsLocalService.sources(scope, agentId)
      .then(rs => { if (live) setRows(rs) })
      .catch(err => { if (live) { setRows([]); setFailed(extractError(err, FAILED)) } })
    return () => { live = false }
  }, [where, agentId])

  if (failed) return <Text px="16px" py="12px" fontSize="12.5px" color="danger.solid" role="alert">{failed}</Text>
  if (rows === null) {
    return <Box px="16px" pb="12px" aria-busy="true">
      {[0, 1, 2].map(i => <Skeleton key={i} h="20px" my="16px" borderRadius="6px" />)}
    </Box>
  }
  if (!rows.length) {
    return <Box px="16px" py="18px" borderTopWidth="1px" borderColor="border.subtle">
      <Text fontSize="14px" fontWeight={500}>{EMPTY_HEADLINE}</Text>
      <Text fontSize="12.5px" color="fg.muted" mt="2px">{EMPTY_BODY}</Text>
      <Button mt="10px" size="sm" variant="outline" onClick={() => navigate(sourcesHref())}>Add a source</Button>
    </Box>
  }

  const all = rows.map(r => r.id)
  const later = laterLocked(rows, value)
  const writes = rows.some(r => !r.database && ticked(value, r.id) && accessOf(value, r.id) === 'change')
  const toggle = (id: string, on: boolean) => {
    if (!on && value.ids === null) setSaid(LATER_TURNED_OFF)
    onChange(tick(value, all, id, on))
  }

  return <>
    <Box role="group" aria-label="Sources">
      {rows.map(r => {
        const id = r.id
        const on = ticked(value, id)
        const access = r.database ? 'read' : accessOf(value, id)
        const closed = Boolean(r.no_access)
        const problem = closed ? '' : r.problem
        const quiet = quietLine(on && access === 'change', limitedHere(r.limited), closed)
        const line = problem || quiet ? `agent-source-${id}` : undefined
        return <Box key={id} px="16px" py="6px">
          <Flex align="center" gap="10px">
            <Box flex="1" minW="0">
              <Checkbox aria-describedby={line} checked={on} disabled={disabled || closed} onChange={c => toggle(id, c)} alignItems="center">
                <Flex align="center" gap="8px" minW="0">
                {r.mark && <VendorMark id={r.mark} size={24} tone="brand" />}
                <Box minW="0">
                  <Text truncate fontSize="13.5px" fontWeight={500} color={on && !closed ? 'fg.default' : 'fg.muted'}>{r.name}</Text>
                  {(r.database || r.host) && <Text truncate fontSize="11.5px" color="fg.muted">
                    {[r.database && DATABASE_TAG, r.host].filter(Boolean).join(' · ')}</Text>}
                </Box>
                </Flex>
              </Checkbox>
            </Box>
            <Box w="140px" flexShrink={0}>
              {r.database
                ? <Text px="10px" fontSize="12.5px" color="fg.muted" aria-label={`${r.name} access: ${DATABASE_ACCESS}`}>{DATABASE_ACCESS}</Text>
                : <OptionSelect size="sm" aria-label={`${r.name} access`} items={ACCESS} value={access} disabled={disabled || !on || closed}
                  onValueChange={v => onChange(setAccess(value, id, v as Access))} />}
            </Box>
          </Flex>
          {problem
            ? <Flex id={line} align="center" gap="4px" ml="26px" fontSize="12.5px" color="warning.solid">
              {problemLine(problem)} ·
              <Button variant="link" size="sm" fontSize="12.5px" color="warning.solid" onClick={() => navigate(sourcesHref(Number(r.id)))}>
                {FIX} ›</Button>
            </Flex>
            : quiet && <Text id={line} ml="26px" fontSize="12px" color="fg.muted">{quiet}</Text>}
        </Box>
      })}
    </Box>
    <Box px="16px" py="10px">
      <Checkbox checked={value.ids === null} disabled={disabled || later} onChange={on => onChange(includeLater(value, all, on))}>
        <Box>
          <Text fontSize="13.5px">Include sources connected later</Text>
          <Text fontSize="12.5px" color="fg.muted">{later ? LATER_LOCKED : value.ids === null ? LATER_ON : LATER_OFF}</Text>
        </Box>
      </Checkbox>
      <Text mt="8px" fontSize="12.5px" color="fg.muted">{READ_NOTE}{writes && ` ${WRITE_NOTE}`}</Text>
    </Box>
    <Text srOnly role="status" aria-live="polite">{said}</Text>
  </>
}
