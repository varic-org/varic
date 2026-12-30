// WHO CAN USE THIS — the one place people are chosen for a connection. Opened from a row's
// menu; everything about people stays in here so the Integrations page stays about connections.
//
// Rendering only: `useAccessDialog` holds the state, `access.ts` every word and decision.
import { useEffect, useId, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import { Badge, Box, Button, Checkbox, Flex, Input, Modal, Radio, Skeleton, Text } from '@varic/ui'
import { TriangleAlert } from '@varic/ui/icons'
import type { Connection } from '../../../services/connectionTypes'
import { Person } from '../TeamTab/Person'
import { COPY, shareButtonId } from './access'
import type { PersonRow } from './access'
import { useAccessDialog } from './useAccessDialog'

/** Past this many people to pick from, the list gets a search. */
const SEARCH_PAST = 8

export interface AccessDialogProps {
  row: Connection
  workspaceId: number | null
  onClose: () => void
  /** The list changed: the page reads its rows again. */
  onChanged: () => void
}

function PersonLine({ person, first, disabled, onToggle }: {
  person: PersonRow; first: boolean; disabled: boolean; onToggle: (on: boolean) => void
}) {
  return (
    <Box px="12px" py="8px" minH="36px" borderTop={first ? undefined : '1px solid'} borderTopColor="border.subtle">
      <Checkbox checked={person.checked} disabled={person.fixed || disabled} onChange={onToggle}
        w="100%" alignItems="center">
        <Flex align="center" justify="space-between" gap="8px" flex="1" minW="0">
          <Box minW="0" opacity={person.suspended ? 0.6 : undefined}>
            <Person name={person.name} email={person.email} />
          </Box>
          {person.badge && (
            <Badge size="sm" tone={person.suspended ? 'warning' : 'neutral'} variant="subtle" flexShrink={0}>
              {person.badge}
            </Badge>
          )}
        </Flex>
      </Checkbox>
    </Box>
  )
}

export function AccessDialog({ row, workspaceId, onClose, onChanged }: AccessDialogProps) {
  const d = useAccessDialog({ row, workspaceId, onClose, onChanged })
  const navigate = useNavigate()
  const refusalId = useId()
  const checked = useRef<HTMLInputElement>(null)
  const { access, draft, people } = d
  const refusal = access?.refusal ?? null
  const loading = !access && !d.loadFailed
  const chosen = draft?.choice === 'restricted' && !refusal
  // The radios cannot take focus while they load, so it moves to the checked one when they can.
  const loaded = Boolean(access)
  useEffect(() => { if (loaded) checked.current?.focus() }, [loaded])
  const alone = d.teamLoaded && Boolean(people) && people!.pickable === 0
  // Focus goes back to the row's Share button that opened this.
  const opener = () => document.querySelector<HTMLElement>(`[data-share="${shareButtonId(row.id)}"]`)

  return (
    <Modal open onOpenChange={(next) => { if (!next) onClose() }} size="sm"
      closeOnOverlayClick={!d.saving} closeOnEsc={!d.saving}
      initialFocusEl={() => checked.current} finalFocusEl={opener} aria-label={COPY.title(row.name)}>
      <Modal.Header>
        <Box>
          <Modal.Title>{COPY.title(row.name)}</Modal.Title>
          <Text textStyle="caption" color="fg.muted" mt="2px">{COPY.sub}</Text>
        </Box>
      </Modal.Header>

      <Modal.Body aria-busy={loading || undefined}>
        {d.loadFailed ? (
          <Flex direction="column" align="flex-start" gap="10px">
            <Text textStyle="bodySmall" color="fg.default">{COPY.loadFailed(row.name)}</Text>
            <Button variant="outline" size="sm" onClick={d.retry}>{COPY.retry}</Button>
          </Flex>
        ) : (
          <>
            <Flex role="radiogroup" aria-label={COPY.group} direction="column" gap="8px">
              <Radio ref={draft?.choice !== 'restricted' || refusal ? checked : undefined}
                name="connection-access" value="everyone" textStyle="bodySmall"
                checked={!draft || draft.choice === 'everyone' || Boolean(refusal)}
                disabled={loading || d.saving} onChange={() => d.choose('everyone')}>
                {COPY.everyone}
              </Radio>
              <Radio ref={chosen ? checked : undefined} name="connection-access" value="restricted"
                textStyle="bodySmall" checked={chosen}
                disabled={loading || d.saving || Boolean(refusal)}
                aria-describedby={refusal ? refusalId : undefined} onChange={() => d.choose('restricted')}>
                {COPY.chosen}
              </Radio>
              {refusal && (
                <Text id={refusalId} textStyle="caption" color="fg.muted" pl="21px">{refusal}</Text>
              )}
            </Flex>

            {loading && (
              <Flex direction="column" gap="8px" mt="12px">
                {[0, 1, 2].map(i => <Skeleton key={i} h="20px" />)}
              </Flex>
            )}

            {chosen && people && (
              <>
                {people.pickable > SEARCH_PAST && (
                  <Input type="search" size="sm" mt="12px" aria-label={COPY.search} placeholder={COPY.search}
                    value={d.query} disabled={d.saving} onChange={e => d.setQuery(e.target.value)} />
                )}
                <Box role="group" aria-label={COPY.list} mt="8px" maxH="280px" overflowY="auto"
                  border="1px solid" borderColor="border.default" borderRadius="10px">
                  {people.rows.map((p, i) => (
                    <PersonLine key={p.userId} person={p} first={i === 0} disabled={d.saving}
                      onToggle={on => d.toggle(p.userId, on)} />
                  ))}
                  {/* Always mounted: a region that arrives with its words is not announced. */}
                  <Box role="status">
                    {people.noMatch && (
                      <Text textStyle="caption" color="fg.muted" px="12px" py="10px"
                        borderTop="1px solid" borderTopColor="border.subtle">
                        {COPY.noMatch(d.query.trim())}
                      </Text>
                    )}
                  </Box>
                  {alone && !d.teamFailed && (
                    <Flex align="center" gap="8px" px="12px" py="10px" wrap="wrap"
                      borderTop="1px solid" borderTopColor="border.subtle">
                      <Text textStyle="caption" color="fg.muted">{COPY.nobody}</Text>
                      {d.canInvite && (
                        <Button variant="link" size="sm" onClick={() => { onClose(); navigate('/devtools?tab=team') }}>
                          {COPY.addPeople}
                        </Button>
                      )}
                    </Flex>
                  )}
                </Box>
                {d.teamFailed && (
                  <Flex align="center" gap="8px" mt="8px">
                    <Text textStyle="caption" color="fg.muted">{COPY.teamFailed}</Text>
                    <Button variant="link" size="sm" onClick={d.retryTeam}>{COPY.retry}</Button>
                  </Flex>
                )}
              </>
            )}

            {d.warns && !refusal && (
              <Flex gap="8px" mt="12px" px="12px" py="10px" borderRadius="8px" bg="warning.subtle">
                <Box color="warning.solid" lineHeight="0" mt="2px" flexShrink={0} aria-hidden="true">
                  <TriangleAlert size={14} />
                </Box>
                <Text textStyle="caption" color="fg.default">{COPY.warning(row.name)}</Text>
              </Flex>
            )}

            {d.losing.length > 0 && (
              <Flex role="alert" gap="8px" mt="12px" px="12px" py="10px" borderRadius="8px" bg="warning.subtle">
                <Box color="warning.solid" lineHeight="0" mt="2px" flexShrink={0} aria-hidden="true">
                  <TriangleAlert size={14} />
                </Box>
                <Box>
                  {d.losing.map(line => <Text key={line} textStyle="caption" color="fg.default">{line}</Text>)}
                </Box>
              </Flex>
            )}

            {d.error && (
              <Flex role="alert" gap="6px" mt="12px" color="danger.solid">
                <Box lineHeight="0" mt="2px" flexShrink={0} aria-hidden="true"><TriangleAlert size={14} /></Box>
                <Text textStyle="caption" color="danger.solid">{d.error}</Text>
              </Flex>
            )}
          </>
        )}
      </Modal.Body>

      <Modal.Footer justifyContent="space-between">
        <Text textStyle="caption" color="fg.muted" aria-live="polite">
          {d.loadFailed || refusal ? '' : d.summary}
        </Text>
        <Flex gap="8px">
          {d.loadFailed || refusal ? (
            <Button variant="outline" onClick={onClose}>{COPY.close}</Button>
          ) : (
            <>
              <Button variant="outline" onClick={onClose} disabled={d.saving}>{COPY.cancel}</Button>
              <Button variant="solid" onClick={d.save} loading={d.saving} disabled={loading || d.saving || !d.dirty}>
                {d.losing.length ? COPY.saveAnyway : COPY.save}
              </Button>
            </>
          )}
        </Flex>
      </Modal.Footer>
    </Modal>
  )
}
