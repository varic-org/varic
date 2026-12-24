import { useState, useEffect, useCallback } from 'react'
import { MarkdownEditor } from '../../design-system'
import { Spinner } from '../../design-system/components/Spinner'
import { Box, Flex, Text, Heading, Button } from '@varic/ui'
import { ConfirmDialog } from '../../components/ConfirmDialog'
import { devtoolsService } from '../../services'
import type { RulebookOut } from '../../services/devtoolsService'
import { extractError } from '../../utils/apiError'
import { rulebookView, rulesCounter } from './rulebookState'

interface Props {
  projectId: number
}

export default function RulebookTab({ projectId }: Props) {
  const [data, setData] = useState<RulebookOut | null>(null)
  const [loading, setLoading] = useState(true)
  const [enabled, setEnabled] = useState(false)
  const [draft, setDraft] = useState('')
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [rescanning, setRescanning] = useState(false)
  const [asking, setAsking] = useState(false)
  const [enabling, setEnabling] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)

  useEffect(() => {
    setLoading(true)
    Promise.all([devtoolsService.getRulebook(projectId), devtoolsService.getProject(projectId)])
      .then(([rb, project]) => {
        setData(rb)
        setEnabled(project.rulebook_enabled)
        setDraft(rb.text)
      })
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [projectId])

  // Polls fast while a scan is in flight, slow otherwise. A draft being edited is never replaced.
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>
    const tick = () => {
      Promise.all([devtoolsService.getRulebook(projectId), devtoolsService.getProject(projectId)])
        .then(([rb, project]) => {
          setData(rb)
          setEnabled(project.rulebook_enabled)
          setDirty(isDirty => {
            if (!isDirty) setDraft(rb.text)
            return isDirty
          })
          const scanning = rb.scan_state === 'scanning' || rb.scan_state === 'pending'
          timer = setTimeout(tick, scanning ? 5000 : 30000)
        })
        .catch(() => { timer = setTimeout(tick, 30000) })
    }
    timer = setTimeout(tick, 5000)
    return () => clearTimeout(timer)
  }, [projectId])

  const handleEnable = () => {
    setEnabling(true)
    setActionError(null)
    devtoolsService.setRulebookEnabled(projectId, true)
      .then(project => setEnabled(project.rulebook_enabled))
      .catch(err => setActionError(extractError(err)))
      .finally(() => setEnabling(false))
  }

  const handleRescan = () => {
    setAsking(false)
    setRescanning(true)
    setActionError(null)
    devtoolsService.rescanRulebook(projectId)
      .then(d => setData(d))
      .catch(err => setActionError(extractError(err)))
      .finally(() => setRescanning(false))
  }

  const handleSave = useCallback(() => {
    setSaving(true)
    setActionError(null)
    devtoolsService.updateRules(projectId, draft)
      .then(d => {
        setData(d)
        setDraft(d.text)
        setDirty(false)
        setSaved(true)
        setTimeout(() => setSaved(false), 3000)
      })
      .catch(err => setActionError(extractError(err)))
      .finally(() => setSaving(false))
  }, [projectId, draft])

  const view = rulebookView(data, rescanning)
  const counter = rulesCounter(draft, data?.limit ?? 0)
  const scanning = data?.scan_state === 'scanning'

  return (
    <Box flex="1" overflowY="auto" px="28px" py="20px">
      <Heading level={2} mb="6px">Rulebook</Heading>
      <Text textStyle="bodySmall" color="fg.muted" mb="20px" maxW="720px">
        How code is written in this project. Every workstream and every agent that changes this
        project's files follows them, whichever model it runs on.
      </Text>

      {loading ? (
        <Flex align="center" gap="8px">
          <Spinner />
          <Text textStyle="bodySmall" color="fg.muted">Loading…</Text>
        </Flex>
      ) : !data ? (
        <Text textStyle="bodySmall" color="danger.solid">Couldn't load the rules. Refresh to try again.</Text>
      ) : !enabled ? (
        <Box maxW="640px" border="1px solid" borderColor="border.default" borderRadius="8px" p="18px 20px" bg="bg.subtle">
          <Text textStyle="body" fontWeight={600} color="fg.default" mb="6px">The rulebook is off for this project</Text>
          <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6" mb="14px">
            Turn them on to read this project's conventions once and follow them in every change.
          </Text>
          {actionError && <Text textStyle="caption" fontSize="12px" color="danger.solid" mb="10px">{actionError}</Text>}
          <Button variant="solid" onClick={handleEnable} disabled={enabling}>
            {enabling ? 'Turning on…' : 'Turn on the rulebook'}
          </Button>
        </Box>
      ) : (
        <Box maxW="1000px" display="flex" flexDirection="column" gap="12px">
          {asking && (
            <ConfirmDialog title="Rescan this project?"
              consequence="The scan reads the project again and replaces these rules, your edits included."
              action="Rescan" onConfirm={handleRescan} onCancel={() => setAsking(false)} />
          )}
          <Flex align="center" gap="10px">
            {(view.chip || view.showSpinner) && (
              <Flex align="center" gap="6px" role="status">
                {view.showSpinner && <Spinner size={12} aria-label="Scanning" />}
                <Text textStyle="caption" fontSize="12px" fontWeight={500}
                  color={view.chipTone === 'accent' ? 'accent.solid' : 'fg.muted'}>
                  {view.chip}
                </Text>
              </Flex>
            )}
            <Box flex="1" />
            <Button variant="outline" size="sm" onClick={() => setAsking(true)} disabled={!view.canRescan}>
              {view.showSpinner ? 'Scanning…' : 'Rescan'}
            </Button>
          </Flex>
          {data.scan_state === 'failed' && (
            <Box p="10px 14px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
              <Text textStyle="bodySmall" fontWeight={700} color="danger.solid" mb="2px">Last scan failed</Text>
              <Text textStyle="bodySmall" color="fg.default">{data.scan_error || "The scan didn't finish. Try Rescan."}</Text>
            </Box>
          )}
          {!draft && !dirty && <Text textStyle="bodySmall" color="fg.muted">{view.body}</Text>}
          <MarkdownEditor value={draft} height={420} preview="edit"
            onChange={v => { setDraft(v ?? ''); setDirty(true) }}
            textareaProps={{ readOnly: scanning, 'aria-label': 'Rules' }} />
          {actionError && <Text textStyle="caption" fontSize="12px" color="danger.solid">{actionError}</Text>}
          <Flex align="center" gap="8px">
            <Text textStyle="caption" fontSize="12px" color={counter.over ? 'danger.solid' : 'fg.muted'}>{counter.label}</Text>
            <Box flex="1" />
            {saved && <Text textStyle="bodySmall" color="success.solid">Saved</Text>}
            {dirty && (
              <>
                <Button variant="outline" size="sm" disabled={saving}
                  onClick={() => { setDraft(data.text); setDirty(false) }}>
                  Discard
                </Button>
                <Button variant="solid" size="sm" onClick={handleSave} disabled={saving || counter.over || scanning}>
                  {saving ? 'Saving…' : 'Save'}
                </Button>
              </>
            )}
          </Flex>
        </Box>
      )}
    </Box>
  )
}
