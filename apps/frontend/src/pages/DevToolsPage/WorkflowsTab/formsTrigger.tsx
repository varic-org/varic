// The trigger node's form: what fires this workflow, what it asks for first, and the
// cron ladder. A plain FUNCTION returning the tree the single-file inspector built
// inline — NOT a component — so React reconciles it exactly as before. It returns a
// FRAGMENT of `sec` blocks so they are siblings inside the Inspector's fieldset.

import { Box, Flex } from '../../../design-system'
import { Button, Field, Input, Select } from '@varic/ui'
import { X } from '@varic/ui/icons'
import { MONO } from './workflowCanvas'
import type { RunInput } from './workflowRunInputs'
import { TRIGGER_OPTIONS, parsePrRef, prRefRepoMismatch } from './workflowRunInputs'
import { DOW, FREQ_HAS_TIME, FREQ_OPTIONS, ordinal, sectionHead } from './inspectorMeta'
import type { InspectorCtx } from './inspectorCtx'

function triggerForm({
  flabel, note, help, sec, pal, dirtify, setDirty, trg, setTrg, trgPr, setTrgPr, projectRepo,
  trgInputs, setTrgInputs, freq, setFreq, dow, setDow, dom, setDom, time, setTime,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>
              {flabel('Run when')}
              <Select value={trg} onChange={e => dirtify(setTrg)(e.target.value)} w="100%" aria-label="Run when">
                <option value="">— choose —</option>
                {TRIGGER_OPTIONS.filter(o => !o.deprecated || o.key === trg).map(o => <option key={o.key} value={o.key}>{o.opt}</option>)}
              </Select>
            </Box>
            <Box {...sec}>
              {sectionHead(pal, 'Asks for', <Box as="span" fontSize="11px" color={pal.muted2}>bind as <Box as="span" fontFamily={MONO}>{'{{ trigger.name }}'}</Box></Box>)}
              {trgInputs.map((inp, i) => (
                <Flex key={i} gap="6px" mb="6px" align="center">
                  <Input value={inp.name} placeholder="name" flex="1" fontSize="12.5px" fontFamily={MONO}
                    aria-label="Input name"
                    onChange={e => { const v = e.target.value; setTrgInputs(xs => xs.map((x, j) => j === i ? { ...x, name: v } : x)); setDirty(true) }} />
                  <Input value={inp.label} placeholder="what to call it" flex="1" fontSize="12.5px"
                    aria-label="Input label"
                    onChange={e => { const v = e.target.value; setTrgInputs(xs => xs.map((x, j) => j === i ? { ...x, label: v } : x)); setDirty(true) }} />
                  <Select value={inp.kind} w="82px" fontSize="12px" aria-label="Input kind"
                    onChange={e => { const v = e.target.value as RunInput['kind']; setTrgInputs(xs => xs.map((x, j) => j === i ? { ...x, kind: v } : x)); setDirty(true) }}>
                    <option value="text">text</option>
                    <option value="number">number</option>
                    <option value="pr">PR</option>
                  </Select>
                  <Box as="button" aria-label="Remove input" title="Remove" px="4px" cursor="pointer" color={pal.muted}
                    onClick={() => { setTrgInputs(xs => xs.filter((_, j) => j !== i)); setDirty(true) }}>
                    <X size={13} />
                  </Box>
                </Flex>
              ))}
              <Button variant="outline" fontSize="12px" px="10px" py="5px" h="auto"
                onClick={() => { setTrgInputs(xs => [...xs, { name: '', label: '', required: true, kind: 'text' }]); setDirty(true) }}>
                ＋ Add an input
              </Button>
              {/* An explainer is help; "nothing asked for" is a state and keeps its box. */}
              {trgInputs.length
                ? help('The Run dialog asks for these. A required one left blank refuses the run rather than failing a step halfway through.')
                : <Box mt="8px">{note('Nothing asked for — this workflow runs straight away.')}</Box>}
            </Box>
            {trg === 'manual.pr' && (() => {
              const parsed = parsePrRef(trgPr)
              const bad = trgPr.trim() !== '' && parsed == null
              // cheap repo sanity check: a pasted URL should match the project's repo
              const connRepo = projectRepo
              const mismatch = prRefRepoMismatch(parsed, connRepo)
              return (
                <Box {...sec}>
                  <Field label="PR (optional)" invalid={bad || mismatch}
                    helperText={!bad && !mismatch ? 'Number or GitHub PR URL. Pins ▶ Run (still editable there); blank asks each time.' : undefined}
                    errorText={bad ? 'Enter a PR number or a github.com/…/pull/… URL'
                      : mismatch ? `That URL is for ${parsed?.repo} — this project uses ${connRepo}` : undefined}>
                    <Input value={trgPr} placeholder="e.g. 214 or a PR URL" fontFamily={MONO} fontSize="13px" w="100%"
                      onChange={e => dirtify(setTrgPr)(e.target.value)} />
                  </Field>
                </Box>
              )
            })()}
            {trg === 'cron' && (
              <Box {...sec}>
                <Box p="12px" bg={pal.cronBg} border={`1px solid ${pal.border}`} borderRadius="10px">
                  {flabel('Frequency')}
                  <Select value={freq} onChange={e => dirtify(setFreq)(e.target.value)} w="100%" aria-label="Frequency">{FREQ_OPTIONS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
                  {freq === 'weekly' && <Box mt="12px">{flabel('On')}<Select value={dow} onChange={e => dirtify(setDow)(e.target.value)} w="100%" aria-label="On">{DOW.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Box>}
                  {freq === 'monthly' && <Box mt="12px">{flabel('Day of month')}<Select value={dom} onChange={e => dirtify(setDom)(e.target.value)} w="100%" aria-label="Day of month">{Array.from({ length: 31 }, (_, i) => String(i + 1)).map(d => <option key={d} value={d}>{ordinal(d)}</option>)}</Select></Box>}
                  {FREQ_HAS_TIME.includes(freq) && <Box mt="12px">{flabel('At time')}<Input type="time" value={time} onChange={e => dirtify(setTime)(e.target.value)} w="140px" aria-label="At time" /></Box>}
                </Box>
              </Box>
            )}
          </>
  )
}

export { triggerForm }
