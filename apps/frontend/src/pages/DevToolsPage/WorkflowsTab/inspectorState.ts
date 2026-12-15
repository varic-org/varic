// Every field the inspector edits, plus the three effects that load and reset them.
//
// A custom hook, so the hooks below run at exactly the position they occupied in the
// single-file component — the same useState list, the same useRef, the same three
// useEffect, in the same order, between useCanvasPalette() and the `if (!step)`
// early return. Nothing here is conditional and nothing was reordered.

import { useEffect, useRef, useState } from 'react'
import { devtoolsService } from '../../../services'
import type { Harness } from '../../../services/devtoolsService'
import type { WorkflowNode } from '../../../services/workflowService'
import { parseList } from './workflowCanvas'
import type { RunInput } from './workflowRunInputs'
import { declaredInputs } from './workflowRunInputs'
import { parseIds, parseStrings } from './workflowShapes'
import { LAST_DITCH_MODEL, triggerKeyFor } from './inspectorMeta'
import type { NodeStep } from './inspectorMeta'
import { sourcesModeFrom } from './sourcesMode'
import { DEFAULT_COMPARATOR, DEFAULT_OP } from './inspectorOptions'
import type { SourcesMode } from './sourcesMode'

function useInspectorForm(step: NodeStep | null, projectId: number, agentPrefill: string) {
  const [name, setName] = useState('')
  const [trg, setTrg] = useState('')
  const [trgPr, setTrgPr] = useState('')  // manual.pr: optional pinned PR (number or URL)
  const [freq, setFreq] = useState('daily')
  const [time, setTime] = useState('09:00')
  const [dow, setDow] = useState('Mon')
  const [dom, setDom] = useState('1')
  const [model, setModel] = useState(agentPrefill || LAST_DITCH_MODEL)
  const [skillIds, setSkillIds] = useState<number[]>([])
  // How this step runs over what it receives. `repeatOver` is the binding written to
  // cfg.input ('' = whatever the wiring hands over, whole); `mergeItem` lays the step's
  // result OVER each item so a verifier can amend the finding it judged instead of
  // replacing it. Both were engine-only, which meant the graph the product SEEDS could
  // not be rebuilt by hand.
  // What this workflow asks for before it runs. Declared here, bound anywhere as
  // `{{ trigger.<name> }}`. Without it the trigger had ONE hardcoded PR field, so every
  // variant of a workflow was a copy of it.
  // Transform / condition: the cheap, exact half of the graph. Both write plain cfg keys
  // the engines read directly — no model, no shape, nothing to parse back.
  const [op, setOp] = useState<string>(DEFAULT_OP)
  const [by, setBy] = useState('')
  const [whereField, setWhereField] = useState('')
  const [whereIs, setWhereIs] = useState('equals')
  const [whereValue, setWhereValue] = useState('')
  const [limit, setLimit] = useState('')
  const [desc, setDesc] = useState(false)
  const [condField, setCondField] = useState('')
  // Queue the changes — the one Pointer step with a form. Optional: '' means "use the
  // default", which is what lets a step dragged from the palette run without ever being
  // opened. Its siblings (model / step budget / screenshots / bands) died with the
  // resolver on 2026-08-27 (EVIDENCE_THROUGH_PLAN §2-3).
  const [ptrBranch, setPtrBranch] = useState('')
  const [condIs, setCondIs] = useState<string>(DEFAULT_COMPARATOR)
  const [condValue, setCondValue] = useState('')
  // What this step may DO. Default NONE: a step that can touch the world should be a
  // choice someone made, not something it arrived with.
  const [stepTools, setStepTools] = useState<string[]>([])
  // The project's sources, as a MODE: off, every source — what every seeded step ships
  // with — or only the connections ticked here, by id. A server that is offered is still
  // offered whole: it declares its tools at run time, so a per-TOOL list cannot be
  // drawn, and Integrations' own toggle still stops a connection everywhere. The ids
  // outlive a mode flip until Apply, so Off → Use only these shows the previous ticks.
  const [sourcesMode, setSourcesMode] = useState<SourcesMode>('off')
  const [sourceIds, setSourceIds] = useState<number[]>([])
  const [trgInputs, setTrgInputs] = useState<RunInput[]>([])
  const [repeatOver, setRepeatOver] = useState('')
  const [mergeItem, setMergeItem] = useState(false)
  const [instructions, setInstructions] = useState('')
  const [options, setOptions] = useState<string[]>([])
  const [optDraft, setOptDraft] = useState('')
  const [editIdx, setEditIdx] = useState<number | null>(null)
  const [editDraft, setEditDraft] = useState('')
  const [connId, setConnId] = useState('')
  const [query, setQuery] = useState('')
  const [readOnly, setReadOnly] = useState(true)
  const [genPrompt, setGenPrompt] = useState('')
  const [genBusy, setGenBusy] = useState(false)
  const [genMsg, setGenMsg] = useState<{ kind: 'err' | 'warn'; text: string } | null>(null)
  const [repo, setRepo] = useState('')
  const [prNum, setPrNum] = useState('')
  const [body, setBody] = useState('')
  const [filePath, setFilePath] = useState('')
  const [fileRef, setFileRef] = useState('')
  const [objective, setObjective] = useState('')
  // R11: coding-node input + delivery
  const [notes, setNotes] = useState('')
  // The issue a coding run implements (bindable: `{{ file.key }}`), and the Create issue
  // node's fields — every one a plain, bindable string.
  const [issueKey, setIssueKey] = useState('')
  const [issueCfg, setIssueCfg] = useState<Record<string, string>>({})
  const [deliveryMode, setDeliveryMode] = useState<'pr' | 'branch'>('pr')
  const [deliveryBase, setDeliveryBase] = useState('')  // '' ⇒ project default branch
  const [harnessId, setHarnessId] = useState('')  // '' ⇒ project default harness
  const [harnesses, setHarnesses] = useState<Harness[]>([])
  const [onFailure, setOnFailure] = useState<'stop' | 'continue'>('stop')
  const [branches, setBranches] = useState<string[]>([])
  const [defaultBranch, setDefaultBranch] = useState('')
  const [dirty, setDirty] = useState(false)
  // A ref so the form-reset effect can read the prefill without re-running (and
  // wiping the user's edits) every time the registry answers.
  const prefillRef = useRef(agentPrefill); prefillRef.current = agentPrefill
  // The registry call is async: a node opened before it lands would sit on the
  // last-ditch tier fallback forever. Fill it the moment the real answer arrives — but only
  // while the node still names nothing, so a user's choice is never overwritten.
  useEffect(() => {
    if (step?.type === 'agent' && !(step.cfg?.model ?? '') && agentPrefill) setModel(agentPrefill)
  }, [step?.id, step?.type, step?.cfg?.model, agentPrefill])

  useEffect(() => {
    if (!step) return
    setName(step.label); setTrg(triggerKeyFor(step)); setTrgPr(step.cfg?.pr ?? '')
    setTrgInputs(declaredInputs([{ id: step.id, type: 'trigger', config: { cfg: step.cfg ?? {} } } as WorkflowNode]))
    setStepTools(parseStrings(step.cfg?.tools))
    // Read the way both engines read it (credentials_core.sources.selected_ids): the
    // on-bit is the string 'true', the selection a JSON array of ids.
    const src = sourcesModeFrom(step.cfg); setSourcesMode(src.mode); setSourceIds(src.ids)
    setOp(step.cfg?.op ?? DEFAULT_OP); setBy(step.cfg?.by ?? '')
    setWhereField(step.cfg?.where_field ?? ''); setWhereIs(step.cfg?.where_is ?? 'equals')
    setWhereValue(step.cfg?.where_value ?? ''); setLimit(step.cfg?.limit ?? '')
    setDesc(String(step.cfg?.desc ?? '') === 'true')
    setCondField(step.cfg?.field ?? ''); setCondIs(step.cfg?.is ?? DEFAULT_COMPARATOR)
    setPtrBranch(step.cfg?.branch ?? '')
    setCondValue(step.cfg?.value ?? '')
    setFreq(step.cfg?.freq ?? 'daily'); setTime(step.cfg?.time ?? '09:00'); setDow(step.cfg?.dow ?? 'Mon'); setDom(step.cfg?.dom ?? '1')
    // '' is a LEGACY node saved before the model was required — show the resolved
    // default so Apply fills it in. The project default's fast tier is the last-ditch
    // fallback (registry unreachable): names no vendor, and never a blank required field.
    setModel(step.cfg?.model || prefillRef.current || LAST_DITCH_MODEL)
    setSkillIds(parseIds(step.cfg?.skills)); setInstructions(step.cfg?.instructions ?? '')
    setRepeatOver(step.cfg?.run_mode === 'all' ? '' : (step.cfg?.input ?? ''))
    setMergeItem(step.cfg?.merge_into_item === 'true')
    setOptions(parseList(step.cfg?.options)); setOptDraft(''); setEditIdx(null); setEditDraft('')
    setConnId(step.cfg?.connection ?? ''); setQuery(step.cfg?.query ?? step.cfg?.sql ?? ''); setReadOnly(step.cfg?.read_only !== 'false'); setGenPrompt(step.cfg?.prompt ?? ''); setGenBusy(false); setGenMsg(null)
    setRepo(step.cfg?.repo ?? ''); setPrNum(step.cfg?.number ?? ''); setBody(step.cfg?.body ?? '')
    setFilePath(step.cfg?.path ?? ''); setFileRef(step.cfg?.ref ?? '')
    setObjective(step.cfg?.objective ?? '')
    setNotes(step.cfg?.notes ?? '')
    setIssueKey(step.cfg?.issue_key ?? '')
    setIssueCfg(Object.fromEntries(ISSUE_FIELDS.map(([k]) => [k, step.cfg?.[k] ?? ''])))
    try {
      const d = step.cfg?.delivery ? JSON.parse(step.cfg.delivery) : {}
      setDeliveryMode(d.mode === 'branch' ? 'branch' : 'pr')
      setDeliveryBase(typeof d.base_branch === 'string' ? d.base_branch : '')
    } catch { setDeliveryMode('pr'); setDeliveryBase('') }
    setHarnessId(step.cfg?.harness ?? '')
    setOnFailure(step.cfg?.on_failure === 'continue' ? 'continue' : 'stop')
    setDirty(false)
  }, [step?.id])

  // R11: lazily load the repo's branches for the delivery base picker (launch_run only);
  // same for the harness list backing the Harness select.
  useEffect(() => {
    if (step?.type !== 'launch_run') return
    let alive = true
    devtoolsService.getBranches(projectId)
      .then(r => { if (alive) { setBranches(r.branches); setDefaultBranch(r.default_branch) } })
      .catch(() => { /* fall back to a free-text default; picker just shows "default branch" */ })
    devtoolsService.listHarnesses(projectId)
      .then(r => { if (alive) setHarnesses(r.harnesses) })
      .catch(() => { /* select still offers "Project default" + any saved id */ })
    return () => { alive = false }
  }, [step?.type, projectId])

  return {
    name, setName, trg, setTrg, trgPr, setTrgPr, freq, setFreq, time, setTime,
    dow, setDow, dom, setDom, model, setModel, skillIds, setSkillIds, op, setOp,
    by, setBy, whereField, setWhereField, whereIs, setWhereIs, whereValue,
    setWhereValue, limit, setLimit, desc, setDesc, condField, setCondField,
    ptrBranch, setPtrBranch,
    condIs, setCondIs, condValue, setCondValue, stepTools, setStepTools,
    sourcesMode, setSourcesMode, sourceIds, setSourceIds,
    trgInputs, setTrgInputs, repeatOver, setRepeatOver, mergeItem, setMergeItem,
    instructions, setInstructions, options, setOptions, optDraft, setOptDraft,
    editIdx, setEditIdx, editDraft, setEditDraft, connId, setConnId, query,
    setQuery, readOnly, setReadOnly, genPrompt, setGenPrompt, genBusy, setGenBusy,
    genMsg, setGenMsg, repo, setRepo, prNum, setPrNum, body, setBody, filePath,
    setFilePath, fileRef, setFileRef, objective, setObjective, notes, setNotes,
    issueKey, setIssueKey, issueCfg, setIssueCfg,
    deliveryMode, setDeliveryMode, deliveryBase, setDeliveryBase, harnessId,
    setHarnessId, harnesses, onFailure, setOnFailure, branches, defaultBranch,
    dirty, setDirty,
  }
}

/** The Create issue node's inputs: cfg key, label, placeholder. */
const ISSUE_FIELDS: [string, string, string][] = [
  ['title', 'Title', 'Blank = the first line of the previous step’s text'],
  ['body', 'Body', 'Blank = the previous step’s text'],
  ['type', 'Ticket type', 'Blank = the tracker’s default (Task)'],
  ['parent', 'Parent ticket key', 'File it under this epic or ticket (optional)'],
  ['fingerprint', 'Fingerprint', 'Same fingerprint = the same finding: comment, never a second ticket'],
]

type InspectorForm = ReturnType<typeof useInspectorForm>

export { ISSUE_FIELDS, useInspectorForm }
export type { InspectorForm }
