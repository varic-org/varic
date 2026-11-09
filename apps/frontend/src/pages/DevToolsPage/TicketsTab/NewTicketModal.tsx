import { useState } from 'react'
import {
  Box,
  Flex,
  Text,
  Code,
  Button,
  Input,
  Textarea,
  Select,
  Field,
  Modal,
} from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { NewTicketForm } from '../../../services/devtoolsService'

interface Props {
  projectId: number
  streamId?: number | null
  onClose: () => void
  onCreated: () => void
}

export default function NewTicketModal({ projectId, streamId = null, onClose, onCreated }: Props) {
  const [form, setForm] = useState<NewTicketForm>({
    type: '',
    prerequisites: [],
    what_to_do: '',
    acceptance_criteria: [],
    notes: '',
    stream_id: streamId,
  })
  const [criteriaInput, setCriteriaInput] = useState('')
  const [prereqInput, setPrereqInput] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const set = (key: keyof NewTicketForm, val: unknown) =>
    setForm(f => ({ ...f, [key]: val }))

  const addCriteria = () => {
    const trimmed = criteriaInput.trim()
    if (!trimmed) return
    set('acceptance_criteria', [...form.acceptance_criteria, trimmed])
    setCriteriaInput('')
  }

  const removeCriteria = (i: number) =>
    set('acceptance_criteria', form.acceptance_criteria.filter((_, idx) => idx !== i))

  const addPrereq = () => {
    const trimmed = prereqInput.trim()
    if (!trimmed || form.prerequisites.includes(trimmed)) return
    set('prerequisites', [...form.prerequisites, trimmed])
    setPrereqInput('')
  }

  const removePrereq = (i: number) =>
    set('prerequisites', form.prerequisites.filter((_, idx) => idx !== i))

  const valid = form.type && form.what_to_do.trim()

  const handleSubmit = () => {
    if (!valid) return
    setSubmitting(true)
    setError(null)
    devtoolsService.createTicket(form, projectId)
      .then(() => { onCreated(); onClose() })
      .catch(e => {
        setError(e?.response?.data?.detail ?? 'Failed to create ticket')
        setSubmitting(false)
      })
  }

  return (
    <Modal open onOpenChange={(o) => { if (!o) onClose() }} size="md" aria-label="New ticket">
      <Modal.Header>
        <Flex justify="space-between" align="center">
          <Modal.Title>New Ticket</Modal.Title>
          <Modal.CloseButton />
        </Flex>
      </Modal.Header>

      <Modal.Body>
        <Box mb="16px">
          <Field label="Type">
            <Select value={form.type} onChange={e => set('type', e.target.value)}>
              <option value="">Select type…</option>
              <option value="backend">backend</option>
              <option value="frontend">frontend</option>
              <option value="fullstack">fullstack</option>
            </Select>
          </Field>
        </Box>

        <Box mb="16px">
          <Field label="Prerequisites">
            <Flex gap="8px" mb="6px">
              <Input
                value={prereqInput}
                onChange={e => setPrereqInput(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && addPrereq()}
                placeholder="Ticket ID, e.g. S7-001"
                flex="1"
              />
              <Button variant="outline" size="sm" onClick={addPrereq}>Add</Button>
            </Flex>
          </Field>
          <Flex gap="6px" wrap="wrap">
            {form.prerequisites.map((p, i) => (
              <Flex
                key={i}
                align="center"
                gap="4px"
                px="8px"
                py="3px"
                borderRadius="20px"
                bg="bg.hover"
                border="1px solid"
                borderColor="border.default"
              >
                <Code textStyle="codeSmall">{p}</Code>
                <Button
                  variant="ghost"
                  size="sm"
                  px="2px"
                  minW="auto"
                  aria-label={`Remove ${p}`}
                  onClick={() => removePrereq(i)}
                >
                  ✕
                </Button>
              </Flex>
            ))}
          </Flex>
        </Box>

        <Box mb="16px">
          <Field label="What to do">
            <Textarea
              value={form.what_to_do}
              onChange={e => set('what_to_do', e.target.value)}
              minH="80px"
            />
          </Field>
        </Box>

        <Box mb="16px">
          <Field label="Acceptance criteria">
            <Flex gap="8px" mb="6px">
              <Input
                value={criteriaInput}
                onChange={e => setCriteriaInput(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && addCriteria()}
                placeholder="Add criterion…"
                flex="1"
              />
              <Button variant="outline" size="sm" onClick={addCriteria}>Add</Button>
            </Flex>
          </Field>
          {form.acceptance_criteria.map((c, i) => (
            <Flex key={i} align="center" gap="8px" mb="4px">
              <Box w="6px" h="6px" borderRadius="2px" border="1px solid" borderColor="border.default" flexShrink={0} />
              <Text textStyle="bodySmall" flex="1">{c}</Text>
              <Button
                variant="ghost"
                size="sm"
                aria-label="Remove criterion"
                onClick={() => removeCriteria(i)}
              >
                ✕
              </Button>
            </Flex>
          ))}
        </Box>

        <Box mb="20px">
          <Field label="Notes">
            <Textarea
              value={form.notes}
              onChange={e => set('notes', e.target.value)}
              minH="60px"
            />
          </Field>
        </Box>

        {error && (
          <Text textStyle="bodySmall" color="danger.solid" mb="12px">
            {error}
          </Text>
        )}
      </Modal.Body>

      <Modal.Footer>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button
          variant="solid"
          disabled={!valid}
          loading={submitting}
          loadingText="Creating…"
          onClick={handleSubmit}
        >
          Create
        </Button>
      </Modal.Footer>
    </Modal>
  )
}
