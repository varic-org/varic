// The connected state of the "Your server" group: the facts box, the model list, and the
// mock's `.rule` footer line under it.
//
// Each listed model carries its stored Test server result and a Test action (D2): only a
// model that passed can be picked in chat, agents and workflows, and testing one here runs
// the checks on the SAVED connection and records the result on it.

import { useEffect, useState } from 'react'
import { Badge, Box, Button, Flex, Text } from '@varic/ui'
// The counted noun comes from the same file as the badge and the sentence — one fact, one
// file, three spellings that cannot drift apart.
import { EMBEDDING_NOUN, NO_TOOLS, NO_TOOLS_NOTE } from '../../ModelPicker/catalog'
import { endpointService } from '../../../services/endpointService'
import type { EndpointScope } from '../../../services/endpointService'
import type { EndpointStatus } from '../../../services/endpointTypes'
import { CheckPanel } from './CheckPanel'
import { STOPPING_LABEL, STOP_LABEL, afterRun, isActive, modelChip, storedTestLine } from './endpointChecks'
import { useEndpointChecks } from './useEndpointChecks'
import { extractError } from '../../../utils/apiError'
import { shortNames } from '../../ModelPicker/shortName'
import type { EndpointView } from './endpointState'
import { serverHeading } from './endpointState'
import { AddFoot, FactsBox, FactsLine, Group, ListCard, ModelRow, ProbeLine } from './serverParts'

interface ConnectedServerProps {
  view: Extract<EndpointView, { kind: 'connected' }>
  checks: EndpointStatus['checks']
  /** A project's own server, or the workspace's. */
  scope: EndpointScope
  /** A fresh status: after a disconnect, or after a test added its result. */
  onChanged: (status: EndpointStatus) => void
  /** Where the key is kept, already worded for the scope (`keyHome`). */
  keyNote: string
  /** Inside a provider card (Settings › AI providers): the model list and its Test alone, under
   *  `label` — the card's own line holds the address, Change and Disconnect. */
  bare?: { label: string }
}

/**
 * The facts line's count, and it has to agree with the list two elements below it.
 *
 * A plain total said "3 models" over a list showing two usable rows and one greyed out, which
 * is the same defect as the probe sentence one screen earlier: true about what the server
 * holds, false about what the project got. When the server classified nothing — vLLM,
 * llama.cpp, LiteLLM, or anything connected before the capability pass existed — there is no
 * split to report and the original wording stands exactly as it was.
 */
const modelCount = (total: number, embedders: number) => {
  if (embedders === 0) return total === 1 ? '1 model' : `${total} models`
  const chat = total - embedders
  const noun = embedders === 1 ? EMBEDDING_NOUN : `${EMBEDDING_NOUN}s`
  return `${chat} for chat · ${embedders} ${noun}`
}

export function ConnectedServer({ view, checks, scope, keyNote, onChanged, bare }: ConnectedServerProps) {
  const [busy, setBusy] = useState(false)
  const test = useEndpointChecks()
  const [testing, setTesting] = useState<string | null>(null)
  const [readBack, setReadBack] = useState('')
  const endedRun = test.run && !isActive(test.run) ? test.run.run_id : ''
  // A finished test of the saved connection was recorded on it: read it back, once.
  useEffect(() => {
    if (!endedRun || endedRun === readBack) return
    setReadBack(endedRun)
    endpointService.get(scope).then(onChanged).catch(() => {})
  }, [endedRun, readBack, scope, onChanged])
  const startTest = (id: string) => {
    setTesting(id)
    test.start(scope, { base_url: '', token: '', model: id }, { stored: true })
  }
  const [error, setError] = useState<string | null>(null)
  // Disconnect destroys a key nobody has a copy of, so it asks first — the same inline
  // confirm a slot's Remove draws in Integrations (`IdentityCard.RemoveConfirm`).
  const [confirming, setConfirming] = useState(false)

  const handleDisconnect = () => {
    setConfirming(false)
    setBusy(true)
    setError(null)
    test.clear()
    endpointService.disconnect(scope)
      .then(onChanged)
      .catch(e => setError(extractError(e, 'Could not disconnect. Please try again.')))
      .finally(() => setBusy(false))
  }

  // DE-DUPLICATED: `_model_ids` does not de-duplicate, and
  // an id listed twice would render two rows under one React `key` — the one input that turns
  // a cosmetic oddity into a reconciliation bug.
  const models = [...new Set(view.models)]
  const shown = shortNames(models)
  const embedders = models.filter(id => view.embeddingModels.includes(id))
  return (
    <Box>
      {!bare && <FactsBox badge={<Badge tone="success" variant="subtle" size="sm" shape="pill">Connected</Badge>}>
        <FactsLine>
          {serverHeading(view.host)}
          {models.length > 0 ? ` · ${modelCount(models.length, embedders.length)}` : ''}
        </FactsLine>
        <FactsLine>
          {view.tokenSet
            ? `A key is stored ${keyNote} and sent only to this server.`
            : 'No key stored — this server did not ask for one.'}
        </FactsLine>
        {/*
          A DURABLE PROPERTY OF THE SERVER belongs in the facts box, not in a banner: it is
          not an error and there is nothing to retry — the box works, it just cannot run the
          half of the product that reads code. The words are the picker catalog's, imported
          rather than re-typed, so the connect form and this box cannot tell one server two
          stories. Rendered only on `no-tools`: 'unknown' and '' mean the probe could not
          ask, and a warning on an absence would sit under every connection made before the
          probe existed.
        */}
        {view.toolSupport === NO_TOOLS && <FactsLine>{NO_TOOLS_NOTE}</FactsLine>}
      </FactsBox>}

      <Group label={bare?.label ?? 'My model'}>
        <ListCard>
          {models.length > 0
            // The server's own order, embedders in place rather than sorted to the bottom:
            // the list is a picture of what that box is serving, and re-ordering it would
            // stop matching what the user sees in `ollama list`.
            ? models.map((id, i) => (
              <ModelRow
                key={id}
                id={id}
                name={shown[id]}
                first={i === 0}
                embedding={view.embeddingModels.includes(id)}
                chip={testing === id && test.run && !isActive(test.run) ? afterRun(test.run, modelChip(checks, id)) : modelChip(checks, id)}
                onTest={() => startTest(id)}
                testing={test.running}
              />
            ))
            : (
              // The mock's `.empty` cell — a list that says why it is empty, not a blank card.
              <Box p="14px 16px">
                <Text textStyle="bodySmall" color="fg.muted">
                  This server listed no models when it was connected.
                </Text>
              </Box>
            )}
          {bare ? null : confirming ? (
            <Box p="12px 16px" borderTop="1px dashed" borderTopColor="border.default">
              <Text textStyle="caption" color="fg.default" lineHeight="1.5">
                Disconnect this server? Its key, address and models are removed from this
                project — you would have to connect it again.
              </Text>
              <Flex gap="8px" mt="10px" wrap="wrap">
                <Button variant="danger" size="sm" onClick={handleDisconnect}>Disconnect server</Button>
                <Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>Cancel</Button>
              </Flex>
            </Box>
          ) : (
            <AddFoot bordered disabled={busy} onClick={() => setConfirming(true)}>
              {busy ? 'Disconnecting…' : 'Disconnect'}
            </AddFoot>
          )}
        </ListCard>
      </Group>

      {testing && <Box mt="12px">
        <Flex align="center" gap="8px" wrap="wrap">
          <Text fontSize="13px" fontWeight={500}>{storedTestLine(test.run, testing, test.total)}</Text>
          {test.running && <Button variant="outline" size="sm" onClick={test.stop} disabled={test.stopping}>
            {test.stopping ? STOPPING_LABEL : STOP_LABEL}</Button>}
        </Flex>
        <CheckPanel checks={test} host={view.host} columns={2} />
      </Box>}

      {error && <ProbeLine message={{ tone: 'error', text: error }} />}

      {/* The mock's `.rule` — the one footer line under the groups. */}
      {!bare && <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="10px" lineHeight="1.5">
        Removes the key from this project, along with the address and its models.
      </Text>}
    </Box>
  )
}
