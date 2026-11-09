// Settings › Naming — the branch and PR-title templates a project names its own work
// with, and the server-rendered dry-run that shows what they mint.
//
// NOTHING about the template language is written here: the placeholders are the
// server's own defaults, the chips and their meanings are its `variables[]`, and every
// rendered name comes from the same code that mints the real branch. A
// `runner/{type}/{slug}-{id}` typed into this file would be a fourth copy of a constant
// that already lives in `branch_naming.py` and its orchestrator mirror — the one copy no
// mint ever exercises, and therefore the first to drift — and it would make a sixth
// variable a frontend change instead of a backend one.
//
// Save is never disabled by the preview's verdict. The preview can be stale, aborted or
// unreachable, and a greyed-out Save with a working template leaves the user nowhere to
// go. The server validates on PATCH and its refusal lands in the same one error surface.

import { useState, useEffect, useRef, useCallback, useLayoutEffect } from 'react'
import type { Dispatch, MutableRefObject, ReactNode, SetStateAction } from 'react'
import { Box, Button, Code, Field, Flex, Grid, HelpPopover, Input, Text, Tooltip } from '@varic/ui'
import { devtoolsService } from '../../../services'
import type { NamingPreview, NamingVariable } from '../../../services/devtoolsService'
import { NamingPreviewCard } from './NamingPreviewCard'
import type { NamingField, SaveRefusal } from './namingState'
import { emptyableTokens, fieldError, insertToken, saveRefusal, variablesFor } from './namingState'

const PREVIEW_DEBOUNCE_MS = 300
// How long a dry-run must be outstanding before the card admits it is working. Under this,
// the answer arrives faster than a dim would read as anything but a flicker.
const PREVIEW_DIM_AFTER_MS = 150

interface TemplateFieldProps {
  label: string
  helperText: string
  /** The server's own default template. Empty until the first dry-run answers — the
   *  alternative is a hardcoded copy of it here. */
  placeholder: string
  value: string
  disabled: boolean
  errorText: string | null
  variables: NamingVariable[]
  inputRef: MutableRefObject<HTMLInputElement | null>
  /** The one HelpPopover, on the first chip row only. */
  help?: ReactNode
  mt?: string
  onChange: (value: string) => void
  onInsert: (token: string) => void
  /** The input now has a caret to insert at. Before the first focus it reports
   *  selectionStart 0, which is indistinguishable from "the user put the caret at the
   *  start" — and inserting at the front of a loaded template is the wrong guess. */
  onFocus: () => void
}

function TemplateField({
  label, helperText, placeholder, value, disabled, errorText, variables,
  inputRef, help, mt, onChange, onInsert, onFocus,
}: TemplateFieldProps) {
  return (
    <Box mt={mt}>
      {/* Field owns the label/aria wiring — it generates the id, points htmlFor at the
          input and aria-describedby at whichever of helper/error is showing. Do not
          hand-roll ids and do not add a second label. */}
      <Field
        label={label}
        helperText={helperText}
        errorText={errorText ?? undefined}
        invalid={!!errorText}
      >
        <Input
          ref={inputRef}
          spellCheck={false}
          autoComplete="off"
          placeholder={placeholder}
          value={value}
          disabled={disabled}
          onFocus={onFocus}
          onChange={e => onChange(e.target.value)}
        />
      </Field>
      {/* A chip is the legend entry AND the insert control, so there is nothing to keep
          in sync; chip + live preview teaches what a variable means faster than any
          sentence. Per field rather than shared, because a row that inserts into
          "whichever input was focused last" is a hidden mode. */}
      <Flex role="group" aria-label={`Insert a variable into ${label}`} gap="6px" wrap="wrap" mt="8px" align="center">
        {variables.map(v => (
          <Tooltip key={v.token} label={v.meaning} placement="top">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={disabled}
              aria-label={`Insert ${v.token} — ${v.meaning}`}
              onClick={() => onInsert(v.token)}
            >
              <Code textStyle="codeSmall" color="inherit">{v.token}</Code>
            </Button>
          </Tooltip>
        ))}
        {help}
      </Flex>
    </Box>
  )
}

function VariablesHelp({ variables }: { variables: NamingVariable[] }) {
  const emptyable = emptyableTokens(variables)
  return (
    <HelpPopover label="Naming variables" size={14}>
      <Grid templateColumns="auto 1fr" columnGap="10px" rowGap="6px" alignItems="baseline">
        {variables.map(v => (
          <Box key={v.token} display="contents">
            <Code textStyle="codeSmall">{v.token}</Code>
            <Text textStyle="bodySmall" color="fg.muted">{v.meaning}</Text>
          </Box>
        ))}
      </Grid>
      {/* The two facts that do not fit in a chip and are the ones that bite: some
          variables are empty at some mint sites, and an empty one collapses rather than
          rendering literally. Which tokens they are comes from the response. */}
      {emptyable && (
        <Text textStyle="caption" color="fg.muted" mt="10px" lineHeight="1.5">
          {emptyable} can come out empty — a stream is often created before its tickets, and
          some runs have no name. varic tidies up the leftover dashes and slashes; if nothing
          but the run id is left, it uses its own name instead.
        </Text>
      )}
    </HelpPopover>
  )
}

interface NamingSectionProps {
  projectId: number
  /** null = still loading. '' is a real value: inherit varic's default. */
  savedBranch: string | null
  savedPrTitle: string | null
  // The in-progress edits live in the PARENT, not here. This pane is unmounted by the
  // section nav (index.tsx renders one section at a time, it does not hide the others),
  // so local draft state meant a click on "Reviews" silently threw away a half-written
  // template while the pane was still saying "unsaved changes".
  branch: string | null
  prTitle: string | null
  setBranch: Dispatch<SetStateAction<string | null>>
  setPrTitle: Dispatch<SetStateAction<string | null>>
  onSaved: (branchTemplate: string, prTitleTemplate: string) => void
}

function NamingSection({
  projectId, savedBranch, savedPrTitle, branch, prTitle, setBranch, setPrTitle, onSaved,
}: NamingSectionProps) {
  const [preview, setPreview] = useState<NamingPreview | null>(null)
  const [previewDown, setPreviewDown] = useState(false)
  const [previewing, setPreviewing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [refusal, setRefusal] = useState<SaveRefusal | null>(null)
  const [showSaved, setShowSaved] = useState(false)
  const savedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const branchRef = useRef<HTMLInputElement | null>(null)
  const titleRef = useRef<HTMLInputElement | null>(null)
  const pendingCaret = useRef<{ el: HTMLInputElement; pos: number } | null>(null)
  // Whether each input has ever held the caret. A blurred input KEEPS its selection, so
  // this is only ever false before the first focus — the one case where selectionStart 0
  // means "no caret" rather than "the start".
  const hasCaret = useRef<Record<NamingField, boolean>>({ branch_template: false, pr_title_template: false })
  // Has a person changed a field since this pane mounted? Only their edits are worth
  // debouncing; a value that arrived from the server is already final.
  const typedRef = useRef(false)
  // The save outlives the pane — the section nav unmounts it — so its continuations must
  // not schedule the "Saved ✓" timer into a component that is gone.
  const aliveRef = useRef(true)
  useEffect(() => () => { aliveRef.current = false }, [])

  // Adopt the loaded values once they arrive.
  useEffect(() => {
    if (savedBranch !== null) setBranch(prev => (prev === null ? savedBranch : prev))
  }, [savedBranch])
  useEffect(() => {
    if (savedPrTitle !== null) setPrTitle(prev => (prev === null ? savedPrTitle : prev))
  }, [savedPrTitle])

  useEffect(() => () => { if (savedTimer.current) clearTimeout(savedTimer.current) }, [])

  // A chip hands focus back with the caret after the token it inserted. Applied after
  // the controlled re-render — set inside the click handler it would land in the
  // pre-insert value.
  useLayoutEffect(() => {
    const pending = pendingCaret.current
    if (!pending) return
    pendingCaret.current = null
    pending.el.focus()
    pending.el.setSelectionRange(pending.pos, pending.pos)
  })

  // The dry-run, debounced and aborted on every keystroke. Out-of-order responses
  // painting a stale name would cost the preview the only thing it has, which is being
  // trustworthy — `live` covers the stale success as well as the abort rejection.
  //
  // TWO delays, and they answer different questions. The DEBOUNCE only applies to text a
  // person typed: on first paint (and on returning to the pane) the values came from the
  // server, nothing is going to change in 300ms, and waiting just holds the card empty.
  // The DIM is not a debounce at all — it is "has this taken long enough to be worth
  // saying so". Locally the round trip is single-digit milliseconds, so dimming on every
  // burst made the card pulse under a type-pause-type rhythm while reporting nothing.
  useEffect(() => {
    if (branch === null || prTitle === null) return
    let live = true
    let dimTimer: ReturnType<typeof setTimeout> | null = null
    const controller = new AbortController()
    const settle = (paint: () => void) => {
      if (dimTimer) clearTimeout(dimTimer)
      if (live) { paint(); setPreviewing(false) }
    }
    const timer = setTimeout(() => {
      dimTimer = setTimeout(() => { if (live) setPreviewing(true) }, PREVIEW_DIM_AFTER_MS)
      devtoolsService.previewNaming(projectId, branch, prTitle, controller.signal)
        .then(p => settle(() => { setPreview(p); setPreviewDown(false) }))
        // Unreachable is degraded, never blocking: the pane says so and the save is
        // untouched.
        .catch(() => settle(() => setPreviewDown(true)))
    }, typedRef.current ? PREVIEW_DEBOUNCE_MS : 0)
    return () => {
      live = false
      clearTimeout(timer)
      if (dimTimer) clearTimeout(dimTimer)
      controller.abort()
    }
  }, [projectId, branch, prTitle])

  const loading = branch === null || prTitle === null
  const dirty = !loading && (branch !== savedBranch || prTitle !== savedPrTitle)

  const handleSave = useCallback(() => {
    if (!dirty || branch === null || prTitle === null) return
    setSaving(true)
    setRefusal(null)
    devtoolsService.updateNamingTemplates(projectId, branch, prTitle)
      .then(p => {
        const savedB = p.branch_template ?? ''
        const savedT = p.pr_title_template ?? ''
        // The templates land whether or not this pane is still mounted — they live in the
        // parent now, and the save succeeded either way.
        onSaved(savedB, savedT)
        if (!aliveRef.current) return
        setShowSaved(true)
        if (savedTimer.current) clearTimeout(savedTimer.current)
        savedTimer.current = setTimeout(() => setShowSaved(false), 1500)
      })
      .catch((e: unknown) => { if (aliveRef.current) setRefusal(saveRefusal(e)) })
      .finally(() => { if (aliveRef.current) setSaving(false) })
  }, [dirty, branch, prTitle, projectId, onSaved])

  const edit = (set: (v: string) => void) => (value: string) => {
    typedRef.current = true
    setRefusal(null)
    set(value)
  }

  const insert = (field: NamingField) => (token: string) => {
    const el = (field === 'branch_template' ? branchRef : titleRef).current
    const value = (field === 'branch_template' ? branch : prTitle) ?? ''
    const placed = el !== null && hasCaret.current[field]
    const start = placed ? el.selectionStart : null
    const end = placed ? el.selectionEnd : null
    const next = insertToken(value, start, end, token)
    setRefusal(null)
    if (field === 'branch_template') setBranch(next.value)
    else setPrTitle(next.value)
    if (el) pendingCaret.current = { el, pos: next.caret }
  }

  const variables = preview?.variables ?? []
  const branchError = fieldError('branch_template', refusal, preview?.branch.detail)
  const titleError = fieldError('pr_title_template', refusal, preview?.pr_title.detail)

  return (
    <Box maxW="640px">
      <Text textStyle="bodySmall" color="fg.muted" mb="18px" lineHeight="1.5">
        How varic names the branches it pushes and titles the pull requests it opens. Leave a
        field empty and varic names it for you.
      </Text>

      <TemplateField
        label="Branch name"
        helperText="Plain text plus any of the variables below. Empty means varic names it."
        placeholder={preview?.defaults.branch ?? ''}
        value={branch ?? ''}
        disabled={loading || saving}
        errorText={branchError}
        variables={variablesFor(variables, 'branch_template')}
        inputRef={branchRef}
        help={variables.length > 0 ? <VariablesHelp variables={variables} /> : undefined}
        onChange={edit(setBranch)}
        onInsert={insert('branch_template')}
        onFocus={() => { hasCaret.current.branch_template = true }}
      />

      <TemplateField
        label="Pull request title"
        helperText="Plain text plus the same variables. Empty means varic titles it."
        placeholder={preview?.defaults.pr_title ?? ''}
        value={prTitle ?? ''}
        disabled={loading || saving}
        errorText={titleError}
        variables={variablesFor(variables, 'pr_title_template')}
        inputRef={titleRef}
        mt="22px"
        onChange={edit(setPrTitle)}
        onInsert={insert('pr_title_template')}
        onFocus={() => { hasCaret.current.pr_title_template = true }}
      />

      <NamingPreviewCard
        preview={preview}
        down={previewDown}
        pending={previewing}
        inherited={branch === '' && prTitle === ''}
        branchInherited={branch === ''}
      />

      {/* A refusal the server did not address to an input — a 500, an offline box. The
          field-scoped ones are already under their field and never repeated here. */}
      {refusal && !refusal.field && (
        <Box mt="16px" p="10px 14px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
          <Text textStyle="bodySmall" color="danger.solid">{refusal.detail}</Text>
        </Box>
      )}

      <Flex align="center" gap="14px" mt="20px">
        <Button variant="solid" onClick={handleSave} disabled={!dirty || saving}>
          {saving ? 'Saving…' : 'Save'}
        </Button>
        {dirty && !saving && <Text textStyle="bodySmall" color="accent.solid">unsaved changes</Text>}
        {showSaved && <Text textStyle="bodySmall" color="success.solid">Saved ✓</Text>}
      </Flex>
    </Box>
  )
}

export { NamingSection }
