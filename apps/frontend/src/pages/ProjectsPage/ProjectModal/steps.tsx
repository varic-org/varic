// The three step bodies and the two banners, same deal as fields.tsx: plain render
// functions over destructured state, so each body stays byte-identical.
import { Cloud, Laptop } from '@varic/ui/icons'
import { Box, Checkbox, Field, Grid, OptionSelect, Text } from '@varic/ui'
import { ProviderList } from '../../../components/ConnectProvider'
import { draftHolder, teamHolder } from '../../../components/ConnectProvider/holders'
import { COPY } from '../../../components/ClaudeAccess/claudeAccess'
import { providerLabel } from '../../../providers/registry'
import { Section } from './Section'
import { CHOOSE_AI } from './aiLane'
import { GitHubStep } from './GitHubStep'
import { AiModelField } from './AiModelField'
import { AiScopeField } from './AiScopeField'
import type { ProjectModalState } from './state'
import type { ProjectFields } from './fields'

const TEAM_KEYS_ELSEWHERE = 'Change the team’s keys in Settings › AI providers.'

function buildSteps(s: ProjectModalState, f: ProjectFields) {
  const {
    isCloudFlow, submitting, githubToken, setGithubToken,
    githubTokenLane, setGithubTokenLane, github, githubStatus,
    rulebookEnabled, setRulebookEnabled,
    harnessItems, harnessId, setHarnessId,
    setHarnessTouched, unfinished, submitError, aiLanes, aiNotice, draft, teamLine,
    aiScope, setAiScope, holdsAi, claude, replacesServer, aiModel, setAiModel, aiModelFor,
  } = s
  const { nameField, repoField, folderField, envField, modeTile } = f

  // ── Step bodies ───────────────────────────────────────────────────────────
  const modeStep = (
    <Section first title="How it runs"
      description="Choose where builds and runs execute. You can’t change this after create.">
      <Grid gridTemplateColumns={{ base: '1fr', sm: '1fr 1fr' }} gap="12px">
        {modeTile('local', <Laptop size={22} strokeWidth={1.8} />, 'Local', 'Runs on this machine using a folder you pick.')}
        {modeTile('cloud', <Cloud size={22} strokeWidth={1.8} />, 'Cloud', 'Runs on varic.ai with your account.')}
      </Grid>
    </Section>
  )

  // Cloud: NAME ONLY. Repository lives with Connect GitHub on the next step, because a
  // first-time connect happens there — offered here it could only ever be free text, and
  // the picker this feature exists for was unreachable for everyone but a returning user.
  const projectStep = isCloudFlow ? (
    <Section first title="Project" description="Name the project. You pick its repository next.">
      {nameField(true)}
    </Section>
  ) : (
    <Section first title="Project" description="Name the project and pick its git folder.">
      {nameField(true)}
      {folderField}
    </Section>
  )

  // THE AI IS CHOSEN FIRST, and it decides the one access block drawn under it. Asked on both
  // flows with the same control: a create with no AI has nothing to run on and every run is
  // refused, so Create waits for the answer (`stepGate.ts`).
  const harnessField = (
    <Field
      label="Which AI builds this project?"
      required
      helperText={harnessId ? 'You can change this any time in project Settings › Harness.' : CHOOSE_AI}
      maxW="360px"
    >
      <OptionSelect
        items={harnessItems}
        value={harnessId}
        onValueChange={(v) => { setHarnessTouched(true); setHarnessId(v) }}
        placeholder="Choose an AI"
        disabled={submitting}
        aria-label="Which AI builds this project?"
      />
    </Field>
  )

  // ONE body for both flows: the picker, then every provider in the one connect list — the same
  // cards Settings › AI providers draws, held here until Create. The chosen AI's are marked.
  // In the app the team's line is drawn too: what it holds, a local project spends.
  const aiHolders = [...(teamLine ? [teamHolder(teamLine, TEAM_KEYS_ELSEWHERE)] : []), draftHolder(draft, !isCloudFlow, aiScope === 'workspace')]
  const aiAccess = (
    <Section first title="AI access" description={COPY.createDescription}>
      {harnessField}
      {/* A gateway chosen and connected: its model, in the one model picker. */}
      {aiModelFor && (
        <Box mt="12px">
          <AiModelField provider={aiModelFor} value={aiModel} onChange={setAiModel}
            workspaceId={claude.workspace?.id} disabled={submitting} />
        </Box>
      )}
      <Box mt="16px">
        <ProviderList scope={{ local: !isCloudFlow }} holders={{ workspace: teamLine?.workspace || (claude.workspace?.name ?? ''), list: aiHolders }}
          note={(id) => (aiLanes.includes(id) || (id === 'endpoint' && harnessId === id) ? 'Needed by the AI you chose' : undefined)} />
      </Box>
      <Text textStyle="caption" color="fg.muted" mt="6px">{COPY.createHelper}</Text>
      {/* Whose it is, asked only once there is something to place (R616). */}
      {holdsAi && (
        <Box mt="16px">
          <AiScopeField value={aiScope} onChange={setAiScope} isCloudFlow={isCloudFlow}
            workspaceName={claude.workspace?.name ?? ''} disabled={submitting} replaces={replacesServer} />
        </Box>
      )}
    </Section>
  )

  const configureStep = isCloudFlow ? (
    <>
      {aiAccess}
      {/* ONE MOTION: connect, then pick from what you granted. The repository field sits
          directly under the Connect row rather than a step back, where it was reachable as a
          picker only by someone who had connected during a PREVIOUS project. */}
      <Section title="GitHub"
        description="Required. Connect an account, then choose the repository runs work in.">
        <GitHubStep
          github={github}
          status={githubStatus}
          tokenLane={githubTokenLane}
          onOpenTokenLane={() => setGithubTokenLane(true)}
          token={githubToken}
          onTokenChange={setGithubToken}
          disabled={submitting}
        />
        {repoField}
      </Section>
      <Section title="Setup" description="How runs behave once the project is created.">
        {envField}
      </Section>
    </>
  ) : (
    <>
      {aiAccess}
      <Section title="Setup" description="How runs behave once the project is created.">
        <Checkbox checked={rulebookEnabled} onChange={setRulebookEnabled}>
          <Box>
            <Text textStyle="bodySmall" fontWeight="500">Generate codebase rulebook</Text>
            <Text textStyle="caption" color="fg.muted" mt="2px">
              Learn this repo's conventions and inject them into every run. Toggle anytime.
            </Text>
          </Box>
        </Checkbox>
        {envField}
      </Section>
    </>
  )

  // Named, not silent. First the AI choice (none made, or the chosen AI has no credential);
  // then a staged extra row that never connected — a thing the user chose, and it genuinely
  // does reappear in Settings → AI providers, where model accounts live, so the promise
  // here is true (R294).
  const connBanner = (aiNotice || unfinished.length > 0) && (
    <Box role="status" aria-live="polite" mt="16px" px="12px" py="8px" borderRadius="6px"
      bg="warning.subtle" border="1px solid" borderColor="warning.solid">
      <Text textStyle="caption" color="fg.default">
        {aiNotice ? <>⚠ {aiNotice}</> : (
          <>
            ⚠ {unfinished.map(r => providerLabel(r.kind)).join(' and ')}{' '}
            {unfinished.length > 1 ? 'are' : 'is'} added but not{' '}
            {isCloudFlow ? 'set up' : 'connected'}. You can create the project now and finish{' '}
            {unfinished.length > 1 ? 'them' : 'it'} any time from Settings → AI providers.
          </>
        )}
      </Text>
    </Box>
  )

  const submitBanner = submitError && (
    <Box role="alert" mt="16px" px="12px" py="8px" borderRadius="6px"
      bg="danger.subtle" border="1px solid" borderColor="danger.solid">
      <Text textStyle="caption" color="fg.default">⚠ {submitError}</Text>
    </Box>
  )

  return { modeStep, projectStep, configureStep, connBanner, submitBanner }
}

type ProjectSteps = ReturnType<typeof buildSteps>

export type { ProjectSteps }
export { buildSteps }
