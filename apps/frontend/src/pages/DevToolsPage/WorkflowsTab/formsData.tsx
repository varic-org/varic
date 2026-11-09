// The forms for every node that moves or judges DATA rather than calling a model:
// the database query and write, the GitHub action and read, the transform, the
// condition, and the fallback for a type with no form of its own. Plain FUNCTIONS
// returning the trees the single-file inspector built inline — NOT components — so
// React reconciles them exactly as before. Each returns a FRAGMENT of `sec` blocks so
// the blocks are siblings inside the Inspector's fieldset (the hairline rule depends on it).

import { Box, Flex, Text } from '../../../design-system'
import { Button, Checkbox, Input, Select, Textarea } from '@varic/ui'
import type { CanvasPalette } from './workflowCanvas'
import { MONO } from './workflowCanvas'
import { sectionHead, typeNote } from './inspectorMeta'
import type { InspectorCtx } from './inspectorCtx'
import { COMPARATORS, needsValue, OPS } from './inspectorOptions'

const intgTab = (pal: CanvasPalette) => <Box as="span" fontSize="11px" color={pal.muted2}>Integrations tab</Box>

function queryForm({
  flabel, lref, note, help, sec, pal, dirtify, setDirty, refs, name, setName, dbConns, connId,
  setConnId, genPrompt, setGenPrompt, genBusy, genMsg, runGenerate, query, setQuery,
  readOnly, setReadOnly,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" /></Box>
            <Box {...sec}>
              {sectionHead(pal, 'Which database', intgTab(pal))}
              {dbConns.length === 0
                ? note(<>No database connections yet — add one in the <b>Integrations</b> tab, then pick it here.</>)
                : (
                  <Select value={connId} onChange={e => dirtify(setConnId)(e.target.value)} w="100%">
                    <option value="">— choose a database —</option>
                    {dbConns.map(c => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
                  </Select>
                )}
            </Box>
            <Box {...sec}>
              {flabel('Describe what to fetch')}
              <Textarea value={genPrompt} onChange={e => dirtify(setGenPrompt)(e.target.value)} rows={2} w="100%" placeholder="e.g. stuck video jobs older than 2 hours" />
              <Button variant="outline" mt="8px" fontSize="12px" px="12px" py="6px" h="auto" loading={genBusy} disabled={genBusy} onClick={runGenerate}>✨ Generate query</Button>
              {genMsg && <Text mt="7px" fontSize="11px" color={genMsg.kind === 'err' ? pal.dangerText : pal.warnText}>{genMsg.text}</Text>}
              {help('Generates SQL from the connection’s schema for you to review below — it never runs until you Test/Activate.')}
            </Box>
            <Box {...sec}>{lref('SQL query', refs, t => { setQuery(q => q + t); setDirty(true) })}<Textarea value={query} onChange={e => dirtify(setQuery)(e.target.value)} rows={5} w="100%" fontFamily={MONO} fontSize="12px" placeholder="SELECT * FROM jobs WHERE status = 'processing' AND updated_at < now() - interval '2 hours'" /></Box>
            <Box {...sec}>
              <Checkbox checked={readOnly} onChange={(v: boolean) => { setReadOnly(v); setDirty(true) }}>
                <Text fontSize="13px" color={pal.text}>Read-only (block writes)</Text>
              </Checkbox>
            </Box>
            <Box {...sec}>{help('Returns rows. Connect a loop or branch after it to act per row.', '0')}</Box>
          </>
  )
}

function actionForm({
  flabel, lref, note, help, sec, pal, dirtify, setDirty, step, refs, name, setName, ghConns, projectRepo,
  connId, setConnId, repo, setRepo, prNum, setPrNum, body, setBody, isGithubComment,
  runsWithoutForm,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" /></Box>
            {isGithubComment ? (
              <>
                <Box {...sec}>{note(<><b>Live action</b> — posts a real comment on the PR or issue when this step runs.</>, true)}</Box>
                <Box {...sec}>
                  {sectionHead(pal, 'GitHub connection', intgTab(pal))}
                  {ghConns.length === 0
                    ? note(<>No GitHub connections yet — add one in the <b>Integrations</b> tab, then pick it here.</>)
                    : (
                      <Select value={connId} w="100%"
                        onChange={e => { const v = e.target.value; dirtify(setConnId)(v); if (v && !repo.trim()) setRepo(projectRepo) }}>
                        <option value="">— choose a GitHub connection —</option>
                        {ghConns.map(c => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
                      </Select>
                    )}
                </Box>
                <Box {...sec}>{lref('Repository', refs, t => { setRepo(t); setDirty(true) })}<Input value={repo} onChange={e => dirtify(setRepo)(e.target.value)} placeholder="owner/name" w="100%" /></Box>
                <Box {...sec}>{lref('PR / issue number', refs, t => { setPrNum(t); setDirty(true) })}<Input value={prNum} onChange={e => dirtify(setPrNum)(e.target.value)} placeholder="e.g. 12 — or insert {{ trigger.pr_number }}" w="100%" /></Box>
                <Box {...sec}>{lref('Comment body', refs, t => { setBody(b => b + t); setDirty(true) })}<Textarea value={body} onChange={e => dirtify(setBody)(e.target.value)} rows={4} w="100%" placeholder="Leave blank to post the previous step's output" /></Box>
                <Box {...sec}>{help(<>Blank body posts the previous step's result. Put a <b>Human gate</b> before this step to require approval first.</>, '0')}</Box>
              </>
            ) : (
              <Box {...sec}>
                {typeNote(pal, step.type)}
                <Box mt="8px">{runsWithoutForm
                  ? note(<><b>Live action</b> — this step runs for real. It takes its inputs from the previous step, so there's nothing to configure here.</>, true)
                  : note(<>This action isn't executable yet — it'll be logged and <b>skipped</b> at run time. GitHub <b>Post comment</b> fires live today.</>)}</Box>
              </Box>
            )}
          </>
  )
}

function destForm({
  flabel, lref, note, help, sec, pal, dirtify, setDirty, refs, name, setName, dbConns, connId,
  setConnId, query, setQuery,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" /></Box>
            <Box {...sec}>{note(<><b>⚠ Destructive</b> — this writes to your database (commits). Put a <b>Human gate</b> before it.</>)}</Box>
            <Box {...sec}>
              {sectionHead(pal, 'Which database', intgTab(pal))}
              {dbConns.length === 0
                ? note(<>No database connections yet — add one in the <b>Integrations</b> tab.</>)
                : (
                  <Select value={connId} onChange={e => dirtify(setConnId)(e.target.value)} w="100%">
                    <option value="">— choose a database —</option>
                    {dbConns.map(c => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
                  </Select>
                )}
            </Box>
            <Box {...sec}>{lref('Write statement', refs, t => { setQuery(q => q + t); setDirty(true) })}<Textarea value={query} onChange={e => dirtify(setQuery)(e.target.value)} rows={4} w="100%" fontFamily={MONO} fontSize="12px" placeholder="UPDATE jobs SET status='queued' WHERE id = {{ For each row · ... }}" /></Box>
            <Box {...sec}>{help(<>Runs an UPDATE/DELETE and commits. Use <b>{'{ } insert'}</b> to target a specific row from an earlier step.</>, '0')}</Box>
          </>
  )
}

function transformForm({
  flabel, note, help, sec, pal, dirtify, setDirty, step, name, setName, op, setOp, by, setBy,
  desc, setDesc, limit, setLimit, whereField, setWhereField, whereIs, setWhereIs,
  whereValue, setWhereValue,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" placeholder="e.g. Drop duplicates" /></Box>
            <Box {...sec}>{flabel('Do what')}
              <Select value={op} onChange={e => { setOp(e.target.value); setDirty(true) }} w="100%" aria-label="Transform operation">
                {OPS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </Select>
            </Box>
            {(op === 'dedupe' || op === 'sort' || op === 'pick') && (
              <Box {...sec}>{flabel(op === 'pick' ? 'Fields to keep' : 'Using which field')}
                <Input value={by} onChange={e => dirtify(setBy)(e.target.value)} w="100%" fontFamily={MONO} fontSize="12.5px"
                  aria-label="Field" placeholder={op === 'pick' ? 'file, line, severity' : 'e.g. file'} />
              </Box>
            )}
            {op === 'sort' && (
              <Box {...sec}><Checkbox checked={desc} onChange={(v: boolean) => { setDesc(v); setDirty(true) }}>
                <Text fontSize="13px" color={pal.text}>Biggest first</Text></Checkbox></Box>
            )}
            {op === 'take' && (
              <Box {...sec}>{flabel('How many')}
                <Input value={limit} onChange={e => dirtify(setLimit)(e.target.value)} w="100%" fontFamily={MONO}
                  aria-label="Limit" placeholder="e.g. 10" /></Box>
            )}
            {op === 'filter' && (
              <Box {...sec}>{flabel('Keep an item when')}
                <Flex gap="6px" mb="6px">
                  <Input value={whereField} onChange={e => dirtify(setWhereField)(e.target.value)} flex="1" fontFamily={MONO} fontSize="12.5px" aria-label="Filter field" placeholder="field" />
                  <Select value={whereIs} onChange={e => { setWhereIs(e.target.value); setDirty(true) }} flex="1" fontSize="12.5px" aria-label="Filter comparison">
                    {COMPARATORS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                  </Select>
                </Flex>
                {needsValue(whereIs) && (
                  <Input value={whereValue} onChange={e => dirtify(setWhereValue)(e.target.value)} w="100%" fontSize="12.5px" aria-label="Filter value" placeholder="value" />
                )}
              </Box>
            )}
            <Box {...sec}>
              {note(<>Runs on whatever the step before it hands over. <b>No model</b> — this is free, instant, and cannot be wrong about the data.</>, true)}
              {help(<>Hands on <Box as="span" fontFamily={MONO}>{`{{ ${step.id}.items }}`}</Box> and <Box as="span" fontFamily={MONO}>{`{{ ${step.id}.count }}`}</Box>. A list makes the next step run once per item.</>)}
            </Box>
          </>
  )
}

function conditionForm({
  flabel, lref, note, help, sec, dirtify, setDirty, refs, name, setName, condField, setCondField,
  condIs, setCondIs, condValue, setCondValue,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" placeholder="e.g. Only if anything was found" /></Box>
            <Box {...sec}>{lref('Check which value', refs, t => { setCondField(t); setDirty(true) })}
              <Input value={condField} onChange={e => dirtify(setCondField)(e.target.value)} w="100%" fontFamily={MONO} fontSize="12.5px"
                aria-label="Condition field" placeholder="e.g. findings — or a {{ binding }}" />
            </Box>
            <Box {...sec}>{flabel('When it')}
              <Select value={condIs} onChange={e => { setCondIs(e.target.value); setDirty(true) }} w="100%" aria-label="Condition comparison">
                {COMPARATORS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </Select>
            </Box>
            {needsValue(condIs) && (
              <Box {...sec}>{flabel('This')}<Input value={condValue} onChange={e => dirtify(setCondValue)(e.target.value)} w="100%" fontSize="12.5px" aria-label="Condition value" /></Box>
            )}
            <Box {...sec}>
              {note(<>Two ways out — <b>yes</b> and <b>no</b>. Wire each to what should happen; leaving one unwired ends that path, and the run says which check sent it there.</>, true)}
              {help(<>No model is asked. "Is this list empty" is a question with an answer, not a judgement.</>)}
            </Box>
          </>
  )
}

function readForm({
  flabel, lref, note, help, sec, pal, dirtify, setDirty, step, refs, name, setName, ghConns, projectRepo,
  connId, setConnId, repo, setRepo, filePath, setFilePath, fileRef, setFileRef,
  isGithubRead, readIsDiff, runsWithoutForm,
}: InspectorCtx) {
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" /></Box>
            {isGithubRead ? (
              <>
                <Box {...sec}>{note(<><b>Live read</b> — fetches the {readIsDiff ? 'PR diff' : 'file'} from GitHub and passes it to the next step.</>, true)}</Box>
                <Box {...sec}>
                  {sectionHead(pal, 'GitHub connection', intgTab(pal))}
                  {ghConns.length === 0
                    ? note(<>No GitHub connections yet — add one in the <b>Integrations</b> tab.</>)
                    : (
                      <Select value={connId} w="100%"
                        onChange={e => { const v = e.target.value; dirtify(setConnId)(v); if (v && !repo.trim()) setRepo(projectRepo) }}>
                        <option value="">— choose a GitHub connection —</option>
                        {ghConns.map(c => <option key={c.id} value={String(c.id)}>{c.name}</option>)}
                      </Select>
                    )}
                </Box>
                <Box {...sec}>{lref('Repository', refs, t => { setRepo(t); setDirty(true) })}<Input value={repo} onChange={e => dirtify(setRepo)(e.target.value)} placeholder="owner/name — blank = from the trigger" w="100%" /></Box>
                {readIsDiff ? (
                  <Box {...sec}>{help(<>The <b>PR number</b> comes from the run — ▶ <b>Run</b> asks for it, and a "When a PR is opened" trigger supplies its own.</>, '0')}</Box>
                ) : (
                  <>
                    <Box {...sec}>{flabel('File path')}<Input value={filePath} onChange={e => dirtify(setFilePath)(e.target.value)} placeholder="e.g. src/index.ts" w="100%" /></Box>
                    <Box {...sec}>{flabel('Branch / ref (optional)')}<Input value={fileRef} onChange={e => dirtify(setFileRef)(e.target.value)} placeholder="defaults to the repo's default branch" w="100%" /></Box>
                  </>
                )}
                <Box {...sec}>{help(<>Leave repo blank to use the <b>trigger</b>'s repo (or the project's connected repo).</>, '0')}</Box>
              </>
            ) : (
              <Box {...sec}>
                {typeNote(pal, step.type)}
                <Box mt="8px">{runsWithoutForm
                  ? note(<><b>Live read</b> — this step fetches for real, targeting the PR from the trigger or the run. Nothing to configure here.</>, true)
                  : note(<>This read isn't executable yet — GitHub <b>PR diff</b> and <b>repo file</b> fetch live today.</>)}</Box>
              </Box>
            )}
          </>
  )
}

function plainForm({ flabel, sec, pal, dirtify, step, name, setName }: InspectorCtx) {
  const about = typeNote(pal, step.type)
  return (
          <>
            <Box {...sec}>{flabel('Name')}<Input value={name} onChange={e => dirtify(setName)(e.target.value)} w="100%" /></Box>
            {about && <Box {...sec}>{about}</Box>}
          </>
  )
}

export { actionForm, conditionForm, destForm, plainForm, queryForm, readForm, transformForm }
