// Workspace settings › Branches & PRs — the branch, PR-title and commit-message templates
// every project in the workspace names its work with (a project only inherits them), the
// ticket link pattern, the "Require a ticket key" rule, the ticket tracker, and the
// server-rendered dry-run. Two columns when there is room: what you edit on the left, what
// you get on the right, kept in view while you type. Read and saved where `source` says (the
// hosted workspace's on the desktop app signed in to a Varic server); read-only for a non-admin.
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
import { useSearchParams } from 'react-router-dom'
import type { MutableRefObject, ReactNode } from 'react'
import { Box, Button, Code, Field, Flex, Grid, HelpPopover, Input, Text, Tooltip } from '@varic/ui'
import type { NamingPreview, NamingTemplates, NamingVariable } from '../../../services/devtoolsService'
import type { NamingSource } from './namingSource'
import { NamingPreviewCard } from './NamingPreviewCard'
import { ISSUE_KEYS_FOCUS, IssueKeyRule } from './IssueKeyRule'
import { IssueTracker } from './IssueTracker'
import type { NamingField, SaveRefusal, TemplateField as TemplateFieldName } from '../SettingsTab/namingState'
import {
  emptyableTokens, fieldError, insertToken, namingDirty, saveRefusal, suggestionOf, variablesFor,
} from '../SettingsTab/namingState'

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
  /** Where it is read, previewed and saved; null = still loading. */
  source: NamingSource | null
  /** null = still loading. '' is a real value: inherit varic's default. */
  saved: NamingTemplates | null
  // The in-progress edits live in the PARENT, not here. This pane is unmounted by the
  // section nav (index.tsx renders one section at a time, it does not hide the others),
  // so local draft state meant a click on another section silently threw away a
  // half-written template while the pane was still saying "unsaved changes".
  draft: NamingTemplates | null
  setDraft: (next: NamingTemplates) => void
  /** `from`: the source it was saved to, so a save that lands after a switch is not shown as the new one's. */
  onSaved: (saved: NamingTemplates, from: NamingSource) => void
}

function NamingSection({ source, saved, draft, setDraft, onSaved }: NamingSectionProps) {
  const [preview, setPreview] = useState<NamingPreview | null>(null)
  const [previewDown, setPreviewDown] = useState(false)
  const [previewing, setPreviewing] = useState(false)
  const [saving, setSaving] = useState(false)
  const [refusal, setRefusal] = useState<SaveRefusal | null>(null)
  const [showSaved, setShowSaved] = useState(false)
  const savedTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const branchRef = useRef<HTMLInputElement | null>(null)
  const titleRef = useRef<HTMLInputElement | null>(null)
  const commitRef = useRef<HTMLInputElement | null>(null)
  const refs = { branch_template: branchRef, pr_title_template: titleRef, commit_template: commitRef }
  const [search] = useSearchParams()
  const current = draft ?? saved
  const branch = current?.branch_template ?? null
  const prTitle = current?.pr_title_template ?? null
  const commit = current?.commit_template ?? null
  const patch = (fields: Partial<NamingTemplates>) => { if (current) setDraft({ ...current, ...fields }) }
  const pendingCaret = useRef<{ el: HTMLInputElement; pos: number } | null>(null)
  // Whether each input has ever held the caret. A blurred input KEEPS its selection, so
  // this is only ever false before the first focus — the one case where selectionStart 0
  // means "no caret" rather than "the start".
  const hasCaret = useRef<Record<TemplateFieldName, boolean>>({ branch_template: false, pr_title_template: false, commit_template: false })
  // Has a person changed a field since this pane mounted? Only their edits are worth
  // debouncing; a value that arrived from the server is already final.
  const typedRef = useRef(false)
  // The save outlives the pane — the section nav unmounts it — so its continuations must
  // not schedule the "Saved ✓" timer into a component that is gone.
  const aliveRef = useRef(true)
  useEffect(() => () => { aliveRef.current = false }, [])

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
    if (!source || branch === null || prTitle === null) return
    let live = true
    let dimTimer: ReturnType<typeof setTimeout> | null = null
    const controller = new AbortController()
    const settle = (paint: () => void) => {
      if (dimTimer) clearTimeout(dimTimer)
      if (live) { paint(); setPreviewing(false) }
    }
    const timer = setTimeout(() => {
      dimTimer = setTimeout(() => { if (live) setPreviewing(true) }, PREVIEW_DIM_AFTER_MS)
      source.preview(branch, prTitle, commit ?? '', controller.signal)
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
  }, [source, branch, prTitle, commit])

  const loading = current === null
  const readOnly = !!source?.readOnly
  const locked = loading || saving || readOnly
  const dirty = !loading && namingDirty(saved, current)

  const handleSave = useCallback(() => {
    if (!dirty || !current || !source || readOnly) return
    setSaving(true)
    setRefusal(null)
    source.save(current)
      .then(next => {
        // The templates land whether or not this pane is still mounted — they live in the
        // parent now, and the save succeeded either way.
        onSaved(next, source)
        if (!aliveRef.current) return
        setShowSaved(true)
        if (savedTimer.current) clearTimeout(savedTimer.current)
        savedTimer.current = setTimeout(() => setShowSaved(false), 1500)
      })
      .catch((e: unknown) => { if (aliveRef.current) setRefusal(saveRefusal(e)) })
      .finally(() => { if (aliveRef.current) setSaving(false) })
  }, [dirty, current, source, readOnly, onSaved])

  const edit = (field: NamingField) => (value: string) => {
    typedRef.current = true
    setRefusal(null)
    patch({ [field]: value })
  }

  const insert = (field: TemplateFieldName) => (token: string) => {
    const el = refs[field].current
    const value = current?.[field] ?? ''
    const placed = el !== null && hasCaret.current[field]
    const start = placed ? el.selectionStart : null
    const end = placed ? el.selectionEnd : null
    const next = insertToken(value, start, end, token)
    setRefusal(null)
    patch({ [field]: next.value })
    if (el) pendingCaret.current = { el, pos: next.caret }
  }

  const variables = preview?.variables ?? []
  const branchError = fieldError('branch_template', refusal, preview?.branch.detail)
  const titleError = fieldError('pr_title_template', refusal, preview?.pr_title.detail)
  const commitError = fieldError('commit_template', refusal, preview?.commit?.detail)

  return (
    <Grid maxW="1120px" gap="28px" alignItems="start"
      templateColumns={{ base: 'minmax(0, 1fr)', lg: 'minmax(0, 1fr) minmax(300px, 400px)' }}>
      <Box minW="0">
        <Text textStyle="bodySmall" color="fg.default" mb="18px" lineHeight="1.5">
          How varic names the branches it pushes and titles the pull requests it opens — for
          every project in this workspace. Leave a field empty and varic names it for you.
        </Text>

        {current && (
          <IssueKeyRule
            require_issue_key={current.require_issue_key}
            issue_key_pattern={current.issue_key_pattern}
            issue_key_required_in={current.issue_key_required_in}
            suggestion={suggestionOf(current)}
            disabled={saving || readOnly}
            patternError={fieldError('issue_key_pattern', refusal, null)}
            placesError={fieldError('issue_key_required_in', refusal, null)}
            focus={search.get('focus') === ISSUE_KEYS_FOCUS}
            onChange={fields => { typedRef.current = true; setRefusal(null); patch(fields) }}
          />
        )}

        <TemplateField
          label="Branch name"
          helperText="Plain text plus any of the variables below. Empty means varic names it."
          placeholder={preview?.defaults.branch ?? ''}
          value={branch ?? ''}
          disabled={locked}
          errorText={branchError}
          variables={variablesFor(variables, 'branch_template')}
          inputRef={branchRef}
          help={variables.length > 0 ? <VariablesHelp variables={variables} /> : undefined}
          onChange={edit('branch_template')}
          onInsert={insert('branch_template')}
          onFocus={() => { hasCaret.current.branch_template = true }}
        />

        <TemplateField
          label="Pull request title"
          helperText="Plain text plus the same variables. Empty means varic titles it."
          placeholder={preview?.defaults.pr_title ?? ''}
          value={prTitle ?? ''}
          disabled={locked}
          errorText={titleError}
          variables={variablesFor(variables, 'pr_title_template')}
          inputRef={titleRef}
          mt="22px"
          onChange={edit('pr_title_template')}
          onInsert={insert('pr_title_template')}
          onFocus={() => { hasCaret.current.pr_title_template = true }}
        />

        <TemplateField
          label="Commit message"
          helperText="How each commit varic writes begins; its summary follows. Empty means varic's own."
          placeholder={preview?.defaults.commit ?? ''}
          value={commit ?? ''}
          disabled={locked}
          errorText={commitError}
          variables={variablesFor(variables, 'commit_template')}
          inputRef={commitRef}
          mt="22px"
          onChange={edit('commit_template')}
          onInsert={insert('commit_template')}
          onFocus={() => { hasCaret.current.commit_template = true }}
        />


        {refusal && !refusal.field && (
          <Box mt="16px" p="10px 14px" borderRadius="6px" bg="danger.subtle" border="1px solid" borderColor="danger.solid">
            <Text textStyle="bodySmall" color="danger.solid">{refusal.detail}</Text>
          </Box>
        )}

        {readOnly ? (
          <Text role="note" textStyle="bodySmall" color="fg.muted" mt="20px">
            Only an admin of this workspace can change how its work is named.
          </Text>
        ) : (
          <Flex align="center" gap="14px" mt="20px">
            <Button variant="solid" onClick={handleSave} disabled={!dirty || saving}>
              {saving ? 'Saving…' : 'Save'}
            </Button>
            {dirty && !saving && <Text textStyle="bodySmall" color="accent.solid">unsaved changes</Text>}
            {showSaved && <Text textStyle="bodySmall" color="success.solid">Saved ✓</Text>}
          </Flex>
        )}
      </Box>

      <Box minW="0" position={{ lg: 'sticky' }} top="0">
        <NamingPreviewCard
          preview={preview}
          down={previewDown}
          pending={previewing}
          inherited={branch === '' && prTitle === ''}
          branchInherited={branch === ''}
          withTicket={!!current?.require_issue_key}
        />
        {current && (
          <IssueTracker
            issue_tracker={current.issue_tracker}
            issue_tracker_scope={current.issue_tracker_scope}
            agents_create_issues={current.agents_create_issues}
            trackers={current.trackers ?? []}
            effective={current.effective}
            disabled={locked}
            trackerError={fieldError('issue_tracker', refusal, null)}
            scopeError={fieldError('issue_tracker_scope', refusal, null)}
            onChange={fields => { typedRef.current = true; setRefusal(null); patch(fields) }}
          />
        )}
      </Box>
    </Grid>
  )
}

export { NamingSection }
