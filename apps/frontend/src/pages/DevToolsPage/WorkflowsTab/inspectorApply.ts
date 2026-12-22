// The write half: the form's fields folded back into the node patch the canvas
// stores. Moved verbatim out of the inspector — the label and subtitle every branch
// composes here are what the card on the canvas then shows.

import { launchRunSub, parsePrRef, TRIGGER_OPTIONS } from './workflowRunInputs'
import { cronSummary, modelLabel, resolveModelId } from './inspectorMeta'
import type { InspectorCtx } from './inspectorCtx'
import { COMPARATORS, needsValue, OPS } from './inspectorOptions'
import { applySourcesMode } from './sourcesMode'

function applyStep({
  step, onApply, setDirty, isTransform, isCondition, isTrigger, isAgent, isLlm,
  isLaunchRun, isQuery, isAction, isDest, isRead, isGithubComment, isGithubRead,
  readIsDiff, actIntg, actCap, dbConns, ghConns, models, name, op, by, desc, limit,
  whereField, whereIs, whereValue, condField, condIs, condValue, trg, freq, time,
  dow, dom, trgInputs, trgPr, skillIds, model, instructions, stepTools, sourcesMode, sourceIds, repeatOver,
  mergeItem, options, objective, notes, issueKey, issueCfg, isCreateIssue, deliveryMode, deliveryBase, defaultBranch,
  harnessId, onFailure, connId, query, readOnly, genPrompt, repo, prNum, body,
  filePath, fileRef, isQueueChanges,
  ptrBranch,
}: InspectorCtx & Flags) {
    if (isTransform) {
      const cfg: Record<string, string> = { ...step.cfg, op, by, desc: desc ? 'true' : '' }
      if (op === 'filter') Object.assign(cfg, { where_field: whereField, where_is: whereIs, where_value: whereValue })
      if (op === 'take') cfg.limit = limit
      const opLabel = OPS.find(([k]) => k === op)?.[1] ?? op
      onApply(step.id, { label: name || 'Transform', sub: by ? `${opLabel.toLowerCase()} · ${by}` : opLabel.toLowerCase(), cfg })
    } else if (isCondition) {
      const cmp = COMPARATORS.find(([k]) => k === condIs)?.[1] ?? condIs
      onApply(step.id, {
        label: name || 'Only if…',
        sub: `${condField || 'value'} ${cmp}${needsValue(condIs) ? ` ${condValue}` : ''}`.trim(),
        cfg: { ...step.cfg, field: condField, is: condIs, value: needsValue(condIs) ? condValue : '' },
      })
    } else if (isQueueChanges) {
      // Only NON-EMPTY settings are written. A blank field must leave the key absent, not
      // present-and-empty: the step treats '' as "use the default", and a stored '' would
      // read as a deliberate choice to anyone opening the JSON later. `apply_bands` is
      // ALWAYS dropped: the bands died with the resolver (EVIDENCE_THROUGH_PLAN §2-3), so
      // Apply on a resolver-era node scrubs the key nothing reads any more.
      const cfg: Record<string, string> = { ...step.cfg }
      for (const k of ['branch', 'apply_bands']) delete cfg[k]
      if (ptrBranch.trim()) cfg.branch = ptrBranch.trim()
      const where = ptrBranch.trim() || 'designer’s branch'
      onApply(step.id, { label: name, sub: `Varic · ${where}`, cfg })
    } else if (isTrigger) {
      if (trg === 'cron') { const { label, sub } = cronSummary(freq, time, dow, dom); onApply(step.id, { label, sub, cfg: { trigger: 'cron', freq, time, dow, dom } }) }
      else {
        const o = TRIGGER_OPTIONS.find(x => x.key === trg)
        if (o) {
          const cfg: Record<string, string> = { trigger: o.key }
          const named = trgInputs.filter(i => i.name.trim())
          cfg.inputs = JSON.stringify(named.map(i => ({ ...i, name: i.name.trim() })))
          const pinned = o.key === 'manual.pr' ? parsePrRef(trgPr) : null
          if (pinned) cfg.pr = String(pinned.number)
          onApply(step.id, {
            label: pinned ? `Run manually · PR #${pinned.number}` : o.label,
            sub: o.sub, cfg,
          })
        }
      }
    } else if (isAgent) {
      const n = skillIds.length
      // Save the resolved CATALOG ID. A legacy alias resolves to its id (both hosts
      // accept either); an id we can't resolve — catalog still loading, a BYO id —
      // is written back exactly as it came in.
      const modelId = resolveModelId(models, model)
      const sub = `agent · ${modelLabel(models, modelId)}${n ? ` · ${n} skill${n === 1 ? '' : 's'}` : ''}`
      const cfg: Record<string, string> = {
        ...(step.cfg || {}),
        kind: 'agent', model: modelId, skills: JSON.stringify(skillIds), instructions,
        // Repeating is a property of the DATA: binding a LIST makes this step run once
        // per item. 'all together' is how a fan converges again.
        tools: JSON.stringify(stepTools),
        ...(repeatOver
          ? { input: repeatOver, run_mode: '', merge_into_item: mergeItem ? 'true' : '' }
          : { run_mode: 'all', merge_into_item: '' }),
      }
      // The sources mode: the on-bit as a STRING like every other cfg value (absent and
      // '' both read as off on the engine side), and the selection key present only in
      // only-these mode — deleted, never emptied, on the other two (sourcesMode.ts).
      applySourcesMode(cfg, sourcesMode, sourceIds)
      onApply(step.id, { label: name, sub, cfg })
    } else if (isLlm) {
      const sub = options.length ? options.join(' / ') : 'one-shot classify'
      // spread the existing cfg first: per-item bindings (`items`, `context`) are
      // set by templates/seeds, not by this form — Apply must never strip them
      onApply(step.id, { label: name, sub, cfg: { ...step.cfg, kind: 'llm', model, instructions, options: JSON.stringify(options) } })
    } else if (isCreateIssue) {
      const cfg = Object.fromEntries(Object.entries(issueCfg).filter(([, v]) => v.trim()).map(([k, v]) => [k, v.trim()]))
      onApply(step.id, { label: name || 'Create ticket', sub: cfg.fingerprint ? 'tracker · by fingerprint' : 'tracker · finding → ticket', cfg })
    } else if (isLaunchRun) {
      onApply(step.id, { label: name, sub: launchRunSub(deliveryMode, deliveryBase, defaultBranch),
        cfg: { objective, notes, ...(issueKey.trim() ? { issue_key: issueKey.trim() } : {}), delivery: JSON.stringify({ mode: deliveryMode, base_branch: deliveryBase }), harness: harnessId, on_failure: onFailure } })
    } else if (isQuery) {
      const conn = dbConns.find(c => String(c.id) === connId)
      const sub = conn ? `${conn.name}${readOnly ? ' · read-only' : ''}` : 'Database · pick a connection'
      onApply(step.id, { label: name, sub, cfg: { integration: 'database', capability: 'query', connection: connId, query, read_only: String(readOnly), prompt: genPrompt } })
    } else if (isAction) {
      if (isGithubComment) {
        const conn = ghConns.find(c => String(c.id) === connId) ?? ghConns[0]
        const sub = `GitHub · post_comment${conn ? ` · ${conn.name}` : ''}`
        onApply(step.id, { label: name, sub, cfg: { integration: 'github', capability: 'post_comment', connection: conn ? String(conn.id) : '', repo, number: prNum, body } })
      } else {
        onApply(step.id, { label: name, cfg: { integration: actIntg, capability: actCap } })
      }
    } else if (isDest) {
      const conn = dbConns.find(c => String(c.id) === connId)
      const sub = conn ? `${conn.name} · write` : 'Database · write · destructive'
      onApply(step.id, { label: name, sub, cfg: { integration: 'database', capability: 'write', connection: connId, sql: query } })
    } else if (isRead) {
      if (isGithubRead) {
        const conn = ghConns.find(c => String(c.id) === connId) ?? ghConns[0]
        const sub = `GitHub · ${actCap}${conn ? ` · ${conn.name}` : ''}`
        const cfg: Record<string, string> = { integration: 'github', capability: actCap, connection: conn ? String(conn.id) : '', repo }
        // pr.diff deliberately writes NO `number`: the PR is a run-time input
        // (Test-run popover / PR-open trigger payload), and a pinned number would
        // silently win over the PR the user just asked to run against.
        if (!readIsDiff) { cfg.path = filePath; cfg.ref = fileRef }
        onApply(step.id, { label: name, sub, cfg })
      } else {
        onApply(step.id, { label: name, cfg: { integration: actIntg, capability: actCap } })
      }
    } else { onApply(step.id, { label: name }) }
    setDirty(false)
}

/** The per-type booleans the inspector derives once and this reads back. They are
    not on InspectorCtx because only apply() branches on all ten at once. */
interface Flags {
  isTrigger: boolean
  isAgent: boolean
  isLlm: boolean
  isQuery: boolean
  isAction: boolean
  isRead: boolean
  isDest: boolean
  isLaunchRun: boolean
  isCreateIssue: boolean
  isTransform: boolean
  isCondition: boolean
  isQueueChanges: boolean
}

export { applyStep }
export type { Flags }
