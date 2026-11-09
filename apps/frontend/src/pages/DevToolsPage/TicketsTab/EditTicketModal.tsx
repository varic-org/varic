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
import type { TicketRow } from '../../../services/devtoolsService'

interface EditFormData {
  what_to_do: string
  prerequisites: string[]
  acceptance_criteria: string[]
  notes: string
  runner_branch: string
  status: string
  type: string
}

interface Props {
  ticket: TicketRow
  projectId: number
  onClose: () => void
  onSaved: (updatedTicket: TicketRow) => void
}

export default function EditTicketModal({ ticket, projectId, onClose, onSaved }: Props) {
  const [form, setForm] = useState<EditFormData>({
    what_to_do: ticket.what_to_do,
    prerequisites: [...ticket.prerequisites],
    acceptance_criteria: [...ticket.acceptance_criteria],
    notes: ticket.notes,
    runner_branch: ticket.runner_branch || '',
    status: ticket.status,
    type: ticket.type,
  })
  const [criteriaInput, setCriteriaInput] = useState('')
  const [prereqInput, setPrereqInput] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const set = (key: keyof EditFormData, val: unknown) =>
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

  const handleSubmit = () => {
    setSubmitting(true)
    setError(null)
    devtoolsService.updateTicket(
      ticket.id,
      {
        what_to_do: form.what_to_do,
        acceptance_criteria: form.acceptance_criteria,
        notes: form.notes,
        prerequisites: form.prerequisites,
        runner_branch: form.runner_branch,
        type: form.type,
        // Only send status when it actually changed. Sending the SAME status (e.g.
        // blocked → blocked) fails the legal-transition check server-side and 409s —
        // which made editing a blocked (or any non-transitioning) ticket impossible.
        // Omitting status means "leave it as-is".
        ...(form.status !== ticket.status ? { status: form.status } : {}),
      },
      projectId
    )
      .then(updatedTicket => { onSaved(updatedTicket); onClose() })
      .catch(e => {
        setError(e?.response?.data?.detail ?? 'Failed to update ticket')
        setSubmitting(false)
      })
  }

  return (
    <Modal open onOpenChange={(o) => { if (!o) onClose() }} size="lg" aria-label="Edit ticket">
      <Modal.Header>
        <Flex justify="space-between" align="center">
          <Modal.Title>Edit {ticket.id}</Modal.Title>
          <Modal.CloseButton />
        </Flex>
      </Modal.Header>

      <Modal.Body>
        {/* Type, Status row */}
        <Flex gap="12px" mb="16px">
          <Field label="Type" flex="1">
            <Select value={form.type} onChange={e => set('type', e.target.value)}>
              <option value="backend">backend</option>
              <option value="frontend">frontend</option>
              <option value="fullstack">fullstack</option>
            </Select>
          </Field>
          <Field label="Status" flex="1">
            <Select value={form.status} onChange={e => set('status', e.target.value)}>
              <option value="ready">ready</option>
              <option value="queued">queued</option>
              <option value="in_progress">in_progress</option>
              <option value="done">done</option>
              <option value="blocked">blocked</option>
            </Select>
          </Field>
        </Flex>

        {/* Branch field */}
        <Box mb="16px">
          <Field label="Branch">
            <Input
              value={form.runner_branch}
              onChange={e => set('runner_branch', e.target.value)}
              placeholder="e.g. runner/job-123"
            />
          </Field>
        </Box>

        {/* Prerequisites */}
        <Box mb="16px">
          <Field label="Prerequisites">
            <Flex gap="8px" mb="6px">
              <Input
                value={prereqInput}
                onChange={e => setPrereqInput(e.target.value)}
                onKeyDown={e => e.key === 'Enter' && addPrereq()}
                placeholder="Ticket ID, e.g. GE-120"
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

        {/* What to do */}
        <Box mb="16px">
          <Field label="What to do">
            <Textarea
              value={form.what_to_do}
              onChange={e => set('what_to_do', e.target.value)}
              minH="100px"
            />
          </Field>
        </Box>

        {/* Acceptance Criteria */}
        <Box mb="16px">
          <Field label="Acceptance Criteria">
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

        {/* Notes */}
        <Box mb="20px">
          <Field label="Notes">
            <Textarea
              value={form.notes}
              onChange={e => set('notes', e.target.value)}
              minH="80px"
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
        <Button variant="solid" loading={submitting} loadingText="Saving…" onClick={handleSubmit}>
          Save
        </Button>
      </Modal.Footer>
    </Modal>
  )
}
