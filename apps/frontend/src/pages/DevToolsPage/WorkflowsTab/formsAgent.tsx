// The two model-calling nodes' forms: the agent (model, skills, tools, repeat mode,
// instructions) and the one-shot classify. Plain FUNCTIONS returning the trees the
// single-file inspector built inline — NOT components — so React reconciles them
// exactly as before. Each returns a FRAGMENT of `sec` blocks so the blocks are siblings
// inside the Inspector's fieldset (the hairline rule depends on it).

import { Box, Flex, Text } from '../../../design-system'
import { Checkbox, Input, Select, Textarea } from '@varic/ui'
import { X } from '@varic/ui/icons'
import { IconButton } from '../../../design-system/components/IconButton'
import { ModelPicker } from '../../../components/ModelPicker'
import { toCatalogModels } from '../../../components/modelCatalog'
import { ReturnsPanel, feedersLine } from './ReturnsPanel'
import { SkillPicker } from './SkillPicker'
import { SourcePicker } from './SourcePicker'
import { TIER_PRESETS, resolveModelId, sectionHead } from './inspectorMeta'
import type { InspectorCtx } from './inspectorCtx'

function agentForm({
  flabel, lref, note, help, sec, pal, dirtify, setDirty, step, refs, name, setName, models,
  model, setModel, connectedProviders, projectId, connect, agentRunnableRuntimes,
  skills, skillIds, setSkillIds, onManageSkills, stepTools, setStepTools, tools,
  sourcesMode, setSourcesMode, sourceIds, setSourceIds, connections, connectionsStatus,
  feeders, repeatOver, setRepeatOver, repeatTargets, mergeItem, setMergeItem,
  instructions, setInstructions,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" /></Box>
            <Box {...sec}>
              {flabel('Model')}
              <ModelPicker
                models={toCatalogModels(models)}
                value={{ model: resolveModelId(models, model) }}
                onChange={v => dirtify(setModel)(v.model)}
                connectedProviders={connectedProviders}
                connect={connect}
                runnableRuntimes={agentRunnableRuntimes}
                scope={{ projectId }}
                // Workflow agent nodes store a MODEL only — no effort field
                // exists on the node, so the thinking row must not render
                // (FB-19: no control that persists nowhere).
                hideThinking
                // The project default at a tier, above the concrete models. A node must
                // name a model to save, and a tier token does — whatever vendor the
                // project selected, resolved at run time.
                presets={TIER_PRESETS}
                ariaLabel="Agent model"
              />
            </Box>
            <Box {...sec}>
              {sectionHead(pal, 'Skills', <Box as="span" cursor="pointer" fontSize="11px" fontWeight={600} color={pal.accent} onClick={onManageSkills}>Create / edit skills</Box>)}
              {skills.length === 0 && skillIds.length === 0
                ? note(<>No skills yet — click <b>Create / edit skills</b> to write your first one.</>)
                : <SkillPicker skills={skills} selected={skillIds} pal={pal} onChange={ids => { setSkillIds(ids); setDirty(true) }} />}
              {/* Returns belongs here: the shape is what the ticked skills declare. */}
              <ReturnsPanel skills={skills} cfgSkills={JSON.stringify(skillIds)} nodeId={step.id} pal={pal} />
            </Box>
            <Box {...sec}>
              {sectionHead(pal, 'Can do', stepTools.length === 0 && <Box as="span" fontSize="11px" color={pal.muted2}>nothing — it only thinks</Box>)}
              {tools.length === 0
                ? note('This build offers no tools yet.')
                : tools.map(t => (
                  <Flex key={t.id} align="flex-start" gap="8px" mb="8px" title={t.summary}>
                    <Box pt="2px">
                      <Checkbox checked={stepTools.includes(t.id)} aria-label={t.label}
                        onChange={(v: boolean) => {
                          setStepTools(xs => v ? [...xs, t.id] : xs.filter(x => x !== t.id))
                          setDirty(true)
                        }} />
                    </Box>
                    <Box minW="0">
                      <Flex align="center" gap="6px">
                        <Text fontSize="13px" fontWeight={500} color={pal.text}>{t.label}</Text>
                        <Box as="span" px="5px" py="0" borderRadius="7px" fontSize="9px" fontWeight={800}
                          textTransform="uppercase" letterSpacing="0.04em"
                          bg={t.band === 'change' ? pal.dangerBg : pal.chipBg}
                          color={t.band === 'change' ? pal.dangerText : pal.muted2}
                          border={`1px solid ${t.band === 'change' ? pal.dangerBorder : pal.border}`}>{t.band}</Box>
                      </Flex>
                      <Text fontSize="12px" lineHeight="1.45" color={pal.muted2} lineClamp={2}>{t.summary}</Text>
                    </Box>
                  </Flex>
                ))}
              {/* Tools only. The sources used to be one switch under this list; they are
                  their own field below now, with their own note, so this one is back to
                  the promise the report keeps: the run names every tool the step called. */}
              {help(<>A step starts with <b>nothing</b>; what you tick here is exactly what it may call, and the run <b>names every tool it actually called</b>.</>)}
            </Box>
            <SourcePicker pal={pal} mode={sourcesMode} ids={sourceIds} connections={connections} status={connectionsStatus}
              onMode={m => { setSourcesMode(m); setDirty(true) }}
              onIds={ids => { setSourceIds(ids); setDirty(true) }} />
            <Box {...sec}>
              {flabel('Runs')}
              <Select value={repeatOver} onChange={e => { setRepeatOver(e.target.value); setDirty(true) }}
                      w="100%" fontSize="12.5px" aria-label="How this step runs">
                <option value="">Once, on everything it receives</option>
                {repeatTargets.map(r => <option key={r.token} value={r.token}>Once per {r.label}</option>)}
              </Select>
              {repeatOver && (
                <Box mt="8px">
                  <Checkbox checked={mergeItem} onChange={(v: boolean) => { setMergeItem(v); setDirty(true) }}>
                    <Text fontSize="13px" color={pal.text}>Add my result to each item, rather than replacing it</Text>
                  </Checkbox>
                </Box>
              )}
              {/* First what arrives, then what happens to it. */}
              {help(feedersLine(feeders))}
              {help(repeatOver
                ? 'Repeating follows the data — a step handed a list runs once per item, in its own context. A failing item carries its error and the rest still run.'
                : repeatTargets.length
                  ? 'Everything at once — what a summary, a gate or a de-duplication step needs.'
                  : 'Nothing upstream hands on a list yet. Give an earlier step a skill that returns one, and it appears here.', '4px')}
            </Box>
            <Box {...sec}>{lref('Custom instructions', refs, t => { setInstructions(i => i + t); setDirty(true) })}<Textarea value={instructions} onChange={e => dirtify(setInstructions)(e.target.value)} rows={4} w="100%" placeholder="Anything specific this agent should focus on…" /></Box>
            <Box {...sec}>{help('LLM + tools + loop. Picks the selected skills + your instructions; code-touching agents run next to your code.', '0')}</Box>
          </>
  )
}

function llmForm({
  flabel, lref, help, sec, pal, dirtify, setDirty, refs, name, setName, instructions,
  setInstructions, options, optDraft, setOptDraft, editIdx, setEditIdx, editDraft,
  setEditDraft, addOption, removeOption, startEdit, commitEdit,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" placeholder="e.g. Triage the comment" /></Box>
            {/* NO model picker here, deliberately: a classify node runs on the project
                default's cheap tier, whatever vendor that is, and never reads cfg.model
                (`exec_classify._call`). Any previously saved cfg.model is preserved by
                apply()'s `...step.cfg` spread. */}
            <Box {...sec}>{flabel('Model')}
              <Text fontSize="12px" color={pal.muted2}>
                Runs on the fast model of this project's AI (Settings → AI) — a one-shot label needs no model choice.
              </Text>
            </Box>
            <Box {...sec}>
              {lref('Decision rule', refs, t => { setInstructions(i => i + t); setDirty(true) })}
              <Textarea value={instructions} onChange={e => dirtify(setInstructions)(e.target.value)} rows={4} w="100%" placeholder="Plain English — how to pick one of the outputs below. e.g. If there are more than 2 rows, say critical, otherwise minor." />
              {help(<>Plain English, <b>not SQL</b> — it reads the incoming data and replies with exactly one output below.</>)}
            </Box>
            <Box {...sec}>
              {flabel('Possible outputs')}
              <Flex wrap="wrap" gap="6px" mb={options.length ? '8px' : '0'}>
                {options.map((o, i) => editIdx === i ? (
                  <Input key={i} autoFocus value={editDraft} onChange={e => setEditDraft(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); commitEdit() } else if (e.key === 'Escape') { setEditIdx(null); setEditDraft('') } }}
                    onBlur={commitEdit} w="120px" h="auto" py="3px" px="9px" fontSize="12px" />
                ) : (
                  <Flex key={i} align="center" gap="5px" px="9px" py="4px" borderRadius="20px" fontSize="12px" fontWeight={600}
                    bg={pal.bandLabelBg} color={pal.purpleText} border={`1px solid ${pal.bandLabelBorder}`}>
                    <Box as="span" cursor="pointer" onClick={() => startEdit(i)} title="Click to rename">{o}</Box>
                    <IconButton aria-label="Remove" onClick={() => removeOption(i)} title="Remove" color="fg.muted"><X size={16} /></IconButton>
                  </Flex>
                ))}
              </Flex>
              <Input value={optDraft} onChange={e => setOptDraft(e.target.value)}
                onKeyDown={e => { if (e.key === 'Enter') { e.preventDefault(); addOption() } }}
                placeholder="Type an option + Enter (e.g. critical)" w="100%" />
            </Box>
            <Box {...sec}>{help('Each output is its own branch — use the + beside each to build what happens. Click an output to rename it; its branch follows (after Apply).', '0')}</Box>
          </>
  )
}

export { agentForm, llmForm }
