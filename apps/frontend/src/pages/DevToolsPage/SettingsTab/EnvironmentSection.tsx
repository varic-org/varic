// Settings › Environment variables — the masked key list, the add-one row and the
// paste-to-upsert box.

import { useState, useEffect, useRef, useCallback, useMemo } from 'react'
import { Box, Flex, Text, Code, Button, Field, Input, PasswordInput, Textarea } from '@varic/ui'
import { devtoolsService } from '../../../services'
import { parseEnv, toSaveEnv } from '../../../utils/appEnv'

// Per-project app-env. The backend is a server-side MERGE/UPSERT + mask-all (values never
// echoed): the paste textarea only ADDS/OVERWRITES the names it contains, leaving every other
// stored variable untouched, and each stored key has a × to REMOVE just that one. This is the
// spec's original design — safe because the backend merges without ever reading a value back
// to the client.
function EnvironmentSection({
  projectId,
  isLocal,
  onCount,
}: {
  projectId: number
  // A LOCAL project in the desktop app (isLocalDesktopRunner): it runs on this computer.
  isLocal: boolean
  onCount: (n: number) => void
}) {
  const [keys, setKeys] = useState<string[] | null>(null)
  const [loadError, setLoadError] = useState(false)
  const [draft, setDraft] = useState('')
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [showSaved, setShowSaved] = useState(false)
  const [removing, setRemoving] = useState<string | null>(null)
  const savedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  // R35 §E: the add-one row (NAME + masked value + Add) alongside the paste box.
  const [oneName, setOneName] = useState('')
  const [oneValue, setOneValue] = useState('')
  const [addingOne, setAddingOne] = useState(false)

  useEffect(() => {
    let active = true
    setLoadError(false)
    devtoolsService.getAppEnv(projectId)
      .then(s => { if (active) { setKeys(s.keys); onCount(s.count) } })
      .catch(() => { if (active) setLoadError(true) })
    return () => { active = false }
  }, [projectId, onCount])

  useEffect(() => () => { if (savedTimer.current) clearTimeout(savedTimer.current) }, [])

  const parsed = useMemo(() => parseEnv(draft), [draft])
  const dirty = draft.trim() !== ''
  const parseError = parsed.error
  const reserved = parsed.reserved

  // Straight through the API, which returns the {keys,count} status directly:
  // env upserts, remove deletes.
  const applyEnv = useCallback(
    (env: Record<string, string>, remove: string[]): Promise<{ keys: string[]; count: number }> =>
      devtoolsService.updateAppEnv(projectId, env, remove),
    [projectId],
  )

  const handleSave = useCallback(() => {
    if (!dirty || saving || parseError) return
    setSaving(true)
    setSaveError(null)
    // UPSERT: send only the pasted (non-reserved) keys as a merge — untouched keys survive.
    applyEnv(toSaveEnv(parsed), [])
      .then(s => {
        setKeys(s.keys)
        onCount(s.count)
        setDraft('')
        setShowSaved(true)
        if (savedTimer.current) clearTimeout(savedTimer.current)
        savedTimer.current = setTimeout(() => setShowSaved(false), 1500)
      })
      .catch((e: unknown) => {
        const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
        setSaveError(detail || (e as Error)?.message || 'Could not save. Please try again.')
      })
      .finally(() => setSaving(false))
  }, [dirty, saving, parseError, applyEnv, parsed, onCount])

  // R35 §E: the add-one row — a single NAME=value upsert with a masked value input.
  const handleAddOne = useCallback(() => {
    const name = oneName.trim()
    if (!name || !oneValue || addingOne) return
    setAddingOne(true)
    setSaveError(null)
    applyEnv({ [name]: oneValue }, [])
      .then(s => {
        setKeys(s.keys)
        onCount(s.count)
        setOneName('')
        setOneValue('')
        setShowSaved(true)
        if (savedTimer.current) clearTimeout(savedTimer.current)
        savedTimer.current = setTimeout(() => setShowSaved(false), 1500)
      })
      .catch((e: unknown) => {
        const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
        setSaveError(detail || (e as Error)?.message || 'Could not save. Please try again.')
      })
      .finally(() => setAddingOne(false))
  }, [oneName, oneValue, addingOne, applyEnv, onCount])

  const handleRemove = useCallback((key: string) => {
    if (removing) return
    setRemoving(key)
    setSaveError(null)
    applyEnv({}, [key])
      .then(s => { setKeys(s.keys); onCount(s.count) })
      .catch((e: unknown) => {
        const detail = (e as { response?: { data?: { detail?: string } } })?.response?.data?.detail
        setSaveError(detail || (e as Error)?.message || `Could not remove ${key}. Please try again.`)
      })
      .finally(() => setRemoving(null))
  }, [removing, applyEnv, onCount])

  return (
    <Box maxW="640px">
      <Text textStyle="label" color="fg.muted" mb="6px">
        Environment variables
      </Text>
      {isLocal ? (
        /* A project on this computer: a ticket builds from
           the folder's own env files (runner `_materialise_local_env_files`) and never reads
           these; setup is what is handed them (`host_agent/setup_unit_local`). */
        <Text textStyle="bodySmall" color="fg.muted" mb="18px" lineHeight="1.5">
          The variables setup uses to get your app running on this computer — database URLs, API
          keys, feature flags. Tickets don{'’'}t read them: they use the{' '}
          <Code textStyle="codeSmall">.env</Code> files already in your project{'’'}s folder.
          They{'’'}re stored encrypted on this computer and never shown again after you save, so
          keep your own copy.
        </Text>
      ) : (
      <Text textStyle="bodySmall" color="fg.muted" mb="18px" lineHeight="1.5">
        The variables your app needs to run — database URLs, API keys, feature flags. varic passes
        them to your app when it runs. They{'’'}re encrypted at rest and never shown again
        after you save, so keep your own copy.
      </Text>
      )}

      {loadError ? (
        <Text textStyle="bodySmall" color="danger.solid">
          {"Couldn't load environment variables. Refresh to try again."}
        </Text>
      ) : keys === null ? (
        <Text textStyle="bodySmall" color="fg.muted">Loading…</Text>
      ) : (
        <>
          {/* Zone 1 — stored keys (masked, read-only reference) */}
          <Flex align="baseline" justify="space-between" mb="8px">
            <Text textStyle="label" color="fg.muted">Currently set</Text>
            {keys.length > 0 && (
              <Text textStyle="caption" color="fg.muted">
                {keys.length} variable{keys.length === 1 ? '' : 's'} · values hidden
              </Text>
            )}
          </Flex>

          {keys.length === 0 ? (
            <Box bg="bg.subtle" border="1px solid" borderColor="border.default" borderRadius="8px" p="14px 16px">
              <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.5">
                No environment variables yet. Add the config your app needs to boot — database URLs,
                API keys, feature flags. Paste your <Code textStyle="codeSmall">.env</Code> below.
              </Text>
            </Box>
          ) : (
            <Box role="list" border="1px solid" borderColor="border.default" borderRadius="8px" overflow="hidden">
              {keys.map((k, i) => {
                const isRemoving = removing === k
                return (
                  <Flex
                    key={k}
                    role="listitem"
                    align="center"
                    gap="10px"
                    px="12px"
                    py="8px"
                    borderTop={i > 0 ? '1px solid' : undefined}
                    borderTopColor={i > 0 ? 'border.subtle' : undefined}
                    opacity={isRemoving ? 0.5 : 1}
                  >
                    <Box as="span" display="inline-block" w="8px" h="8px" borderRadius="50%"
                      bg="success.solid" flexShrink="0" />
                    <Code textStyle="codeSmall" flex="1" color="fg.default">{k}</Code>
                    <Text textStyle="caption" color="fg.muted" aria-hidden="true">••••••••</Text>
                    <Button
                      variant="ghost"
                      size="sm"
                      aria-label={`Remove ${k}`}
                      title={`Remove ${k}`}
                      onClick={() => handleRemove(k)}
                      disabled={!!removing}
                    >
                      ✕
                    </Button>
                  </Flex>
                )
              })}
            </Box>
          )}

          {/* R35 §E: add-one row — a single variable without pasting a whole .env. */}
          <Box mt="20px">
            <Field label="Add one variable">
              <Flex gap="8px" align="flex-start" wrap="wrap">
                <Input
                  value={oneName}
                  onChange={e => setOneName(e.target.value)}
                  placeholder="NAME"
                  aria-label="Variable name"
                  fontFamily="mono"
                  spellCheck={false}
                  maxW="200px"
                  disabled={addingOne}
                />
                <Box flex="1" minW="200px">
                  <PasswordInput
                    value={oneValue}
                    onChange={e => setOneValue(e.target.value)}
                    placeholder="value"
                    aria-label="Variable value"
                    disabled={addingOne}
                  />
                </Box>
                <Button variant="solid" onClick={handleAddOne}
                  disabled={addingOne || !oneName.trim() || !oneValue}>
                  {addingOne ? 'Adding…' : 'Add'}
                </Button>
              </Flex>
            </Field>
          </Box>

          {/* Zone 2 — paste-to-upsert (FOCAL) */}
          <Box mt="20px">
            <Field label="Add or update variables">
              <Textarea
                rows={6}
                spellCheck={false}
                fontFamily="mono"
                placeholder={'DATABASE_URL=postgres://…\nSTRIPE_KEY=sk_live_…\nFEATURE_NEW_UI=true'}
                value={draft}
                onChange={e => setDraft(e.target.value)}
                disabled={saving}
              />
              <Text textStyle="caption" fontSize="12px" color="fg.muted" mt="6px" lineHeight="1.5">
                One <Code textStyle="codeSmall">NAME=value</Code> per line. Existing names are
                overwritten; everything else you{'’'}ve saved is left alone. To delete a variable,
                use its <Code textStyle="codeSmall">✕</Code> above. Blank lines and{' '}
                <Code textStyle="codeSmall">#</Code> comments are ignored. Names like{' '}
                <Code textStyle="codeSmall">PORT</Code>, <Code textStyle="codeSmall">NODE_ENV</Code>,{' '}
                <Code textStyle="codeSmall">PATH</Code>, <Code textStyle="codeSmall">HOME</Code>,{' '}
                <Code textStyle="codeSmall">CI</Code> and varic{'’'}s own (
                <Code textStyle="codeSmall">VARIC_*</Code>) are reserved and skipped.
              </Text>
            </Field>
          </Box>

          {/* Parse error (blocking) wins over the reserved warning. */}
          {parseError ? (
            <Box role="alert" mt="16px" p="10px 14px" borderRadius="6px" bg="danger.subtle"
              border="1px solid" borderColor="danger.solid">
              <Text textStyle="bodySmall" color="danger.solid">{parseError}</Text>
            </Box>
          ) : reserved.length > 0 ? (
            <Box role="status" aria-live="polite" mt="16px" p="10px 14px" borderRadius="6px"
              bg="warning.subtle" border="1px solid" borderColor="warning.solid">
              <Text textStyle="bodySmall" color="warning.solid" lineHeight="1.5">
                ⚠ Reserved names are managed by varic and can{'’'}t be overridden —{' '}
                <Code textStyle="codeSmall" color="warning.solid">{reserved.join(', ')}</Code> won{'’'}t
                be applied. Everything else will save normally.
              </Text>
            </Box>
          ) : null}

          {saveError && (
            <Box role="alert" mt="16px" p="10px 14px" borderRadius="6px" bg="danger.subtle"
              border="1px solid" borderColor="danger.solid">
              <Text textStyle="bodySmall" color="danger.solid">{saveError}</Text>
            </Box>
          )}

          <Flex align="center" gap="14px" mt="20px">
            <Button variant="solid" onClick={handleSave} disabled={!dirty || saving || !!parseError}>
              {saving ? 'Saving…' : 'Save'}
            </Button>
            {dirty && !saving && (
              <Text textStyle="bodySmall" color="accent.solid">unsaved changes</Text>
            )}
            {showSaved && (
              <Text textStyle="bodySmall" color="success.solid">Saved ✓</Text>
            )}
          </Flex>
        </>
      )}
    </Box>
  )
}

export { EnvironmentSection }
