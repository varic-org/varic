// The five field builders. Plain render functions, not components — React reconciles
// the returned trees exactly as it did when they were closures in the component. The
// state object is destructured back into the same local names so every body below is
// byte-identical to the single-file original.
import type { ReactNode } from 'react'
import { Badge, Box, Button, Code, Field, Flex, Input, Text, Textarea } from '@varic/ui'
import type { ExecutionMode } from './types'
import { GitHubRepoPicker } from '../../../components/GitHubRepoPicker'
import { RepoCheckNotes, RepoCheckRow, RepoHatch } from './RepoCheck'
import { NO_REPOS } from './recheck'
import type { ProjectModalState } from './state'

function buildFields(s: ProjectModalState) {
  const {
    name, setName, nameError, nameInputRef, submitting, setNameTouched,
    githubRepo, setGithubRepo, setRepoBlurred, repoError, github, githubStatus, editRepoControl,
    gitInitState, gitInitError, folderPath, folderIsGit, folderBasename,
    handlePickFolder, handleInitGit,
    appEnvText, setAppEnvText, envParsed, executionMode, setExecutionMode,
  } = s

  // ── Field builders ────────────────────────────────────────────────────────
  const nameField = (capped: boolean) => (
    <Field
      label="Name"
      required
      invalid={nameError}
      errorText="Project name is required"
      helperText={`${name.length} / 100`}
      maxW={capped ? '340px' : undefined}
    >
      <Input
        ref={nameInputRef}
        placeholder="e.g. Acme storefront"
        value={name}
        onChange={(e) => { setName(e.target.value); setNameTouched(true) }}
        invalid={nameError}
        autoFocus
        maxLength={100}
        disabled={submitting}
      />
    </Field>
  )

  // THREE SHAPES, one for each thing the account grant makes true. `githubStep.ts` decides
  // which; this only draws it.
  //
  // HIDDEN, NOT DISABLED, while a grant waits on an org admin: an empty picker reads as "you
  // granted no repositories", and a disabled empty picker is the same lie with the cursor
  // turned off. A vanished field still needs explaining — and since the field moved to sit
  // directly under the Connect row, `GitHubStep` is already printing `status.lane` two
  // millimetres above. Rendering it here too was the same sentence twice.
  //
  // And free TEXT while nothing is connected, rather than an empty picker for the same
  // reason — you can still paste a token and type a repo, which is the whole of the
  // paste-is-a-peer rule applied to the field beside it.
  const repoField = githubStatus.repoField === 'hidden' ? null
    : githubStatus.repoField === 'picker' ? (
    // NO `label` ON THE FIELD: the header row below carries it, because `Field` draws its
    // label as a real `<label htmlFor>` and a button inside one drives the control it labels.
    // The picker keeps its `aria-label`, so the accessible name is where it always was.
    <Field helperText="Only repositories you granted Varic access to.">
      {/* THE RE-CHECK, and it is the honest UI for a list nothing pushes. There is no
          `installation` webhook — every list here is a pull — so after somebody grants access
          on github.com and comes back, this screen still shows what it read before they left,
          and until now a REMOUNT was the only way to ask again. */}
      <RepoCheckRow label="Repository" checkedAt={github.checkedAt} checking={github.checking}
        disabled={submitting} onCheck={github.recheck} />
      {/* THE PICKER MUST NOT BLANK WHILE A CHECK RUNS. It keeps its current selection through
          the request — a spinner in place of the list would throw away the repo the user had
          already chosen, for a refresh they asked for as an afterthought.

          EMPTY IS ITS OWN SENTENCE, though, and not an empty picker: "no repositories match"
          says the search was too narrow when the truth is the grant covers nothing at all.
          `checking` guards the first frame so a mid-flight list never reads as none. */}
      {github.repos.length === 0 && !github.checking ? (
        <Box border="1px solid" borderColor="border.default" borderRadius="10px"
          bg="bg.subtle" p="14px">
          <Text textStyle="bodySmall" color="fg.default">{NO_REPOS}</Text>
        </Box>
      ) : (
        <GitHubRepoPicker
          repos={github.repos}
          value={githubRepo}
          onChange={setGithubRepo}
          disabled={submitting}
          aria-label="Repository"
        />
      )}
      {/* What the last read DID — at most one line, usually none. A failed re-check dates the
          list it did not replace (R299); a successful one only speaks up if it found
          something. */}
      <RepoCheckNotes checkedAt={github.checkedAt} checkFailed={github.checkFailed}
        newRepos={github.newRepos} />
      {/* THE ESCAPE HATCH AT THE BOTTOM OF THE LIST — the one thing a connected wizard had no
          control for. `canConnect` is false once the grant is live, so `GitHubStep` draws no
          button at all, and a repository outside the grant could only be reached from another
          project's Integrations tab or from github.com by hand.

          IT LIVES HERE AND NOT IN `GitHubStep`, which is the whole placement claim: `steps.tsx`
          draws the step and THEN this field, so anything added up there renders above the list.
          "The one you want isn't here" only reads under the list it is about. */}
      <RepoHatch label={githubStatus.manageRepos} promoted={github.repos.length === 0}
        disabled={submitting} onClick={github.install} />
    </Field>
  ) : (
    <Field
      label="Repository"
      required
      invalid={repoError}
      errorText="Invalid format. Use owner/repository"
      helperText="Runs work in this repository and open pull requests here."
    >
      <Input
        placeholder="owner/repository"
        value={githubRepo}
        onChange={(e) => setGithubRepo(e.target.value)}
        onBlur={() => setRepoBlurred(true)}
        invalid={repoError}
        disabled={submitting}
      />
    </Field>
  )

  // EDIT MODE'S Repository field — *"when edit .. we should allow to change repo"*. The edit
  // panel has always drawn its own box and none of Connect GitHub ever reached it, so a repo
  // picked from the grant one screen earlier could only be RETYPED here, by hand, exactly.
  //
  // Two shapes, never the wizard's third (`editRepoField`): the picker when this project's own
  // grant can list repositories, and today's free text otherwise. The label keeps its existing
  // wording — this panel says "GitHub repository" where the wizard, sitting under a GitHub row
  // that already names the vendor, says "Repository".
  const editRepoField = editRepoControl === 'picker' ? (
    <Field helperText="Only repositories you granted Varic access to.">
      {/* THE SAME RE-CHECK, and this panel needs it MORE than the wizard does: it has no GitHub
          row at all, so there is no `Check again` anywhere near it and no remount short of
          closing the panel. */}
      <RepoCheckRow label="GitHub repository" checkedAt={github.checkedAt}
        checking={github.checking} disabled={submitting} onCheck={github.recheck} />
      {github.repos.length === 0 && !github.checking ? (
        <Box border="1px solid" borderColor="border.default" borderRadius="10px"
          bg="bg.subtle" p="14px">
          <Text textStyle="bodySmall" color="fg.default">{NO_REPOS}</Text>
        </Box>
      ) : (
        <GitHubRepoPicker
          repos={github.repos}
          value={githubRepo}
          onChange={setGithubRepo}
          disabled={submitting}
          aria-label="GitHub repository"
        />
      )}
      <RepoCheckNotes checkedAt={github.checkedAt} checkFailed={github.checkFailed}
        newRepos={github.newRepos} />
      {/* THE SAME ESCAPE HATCH, and this panel needs it MORE than the wizard does. It has no
          GitHub row at all — no status line, no Connect button, nothing that could ever reach
          the install page — so a person editing a project to point it at a repository outside
          the grant had no control on this screen and no explanation either. Same door, same
          words, same place relative to the list, because it is the same job. */}
      <RepoHatch label={githubStatus.manageRepos} promoted={github.repos.length === 0}
        disabled={submitting} onClick={github.install} />
    </Field>
  ) : (
    <Field
      label="GitHub repository"
      invalid={repoError}
      errorText="Invalid format. Use owner/repository"
      helperText="Format: owner/repository (optional)"
    >
      <Input
        placeholder="owner/repository"
        value={githubRepo}
        onChange={(e) => setGithubRepo(e.target.value)}
        onBlur={() => setRepoBlurred(true)}
        invalid={repoError}
        disabled={submitting}
      />
    </Field>
  )

  const folderField = (
    <Field
      label="Project folder"
      required
      invalid={gitInitState === 'error'}
      errorText={`Couldn't initialize a git repo. ${gitInitError ?? ''}`}
      helperText={!folderPath ? "Pick the folder that holds this project's code." : undefined}
    >
      <Flex gap="10px" align="center" wrap="wrap">
        <Button variant="outline" onClick={handlePickFolder}
          disabled={submitting || gitInitState === 'running'}>
          {folderPath ? 'Change folder…' : 'Choose folder…'}
        </Button>
        {folderPath && folderIsGit && <Badge tone="success">✓ git repo</Badge>}
      </Flex>
      {folderPath && (
        <Text fontFamily="mono" textStyle="caption" color="fg.muted" css={{ wordBreak: 'break-all' }}>
          {folderPath}
        </Text>
      )}
      {gitInitState === 'done' && (
        <Text textStyle="caption" color="success.solid">
          ✓ Initialized a git repo with an empty first commit.
        </Text>
      )}
      {folderPath && !folderIsGit && (
        <Box role="status" aria-live="polite"
          border="1px solid" borderColor="border.default"
          borderRadius="10px" bg="bg.subtle" p="14px" mt="4px">
          <Flex direction="column" gap="10px">
            <Text textStyle="bodySmall" fontWeight="600" color="fg.default">
              This folder isn’t a git repo yet.
            </Text>
            <Text textStyle="caption" color="fg.muted" lineHeight="1.5">
              varic needs git to track changes. We can set one up here — nothing else in
              the folder is touched.
            </Text>
            {gitInitState === 'error' ? (
              <Button variant="outline" onClick={handleInitGit} disabled={submitting}
                alignSelf="flex-start">
                Try again
              </Button>
            ) : (
              <Button onClick={handleInitGit} disabled={submitting}
                loading={gitInitState === 'running'} loadingText="Initializing…"
                alignSelf="flex-start"
                css={{ maxWidth: '320px', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                Initialize git repo in {folderBasename}
              </Button>
            )}
          </Flex>
        </Box>
      )}
    </Field>
  )

  const envField = (
    <Field
      label="Environment variables"
      helperText="One KEY=VALUE per line. Encrypted at rest. Edit later in Settings → Environment."
    >
      <Textarea
        minHeight="200px"
        fontFamily="mono"
        spellCheck={false}
        placeholder={'DATABASE_URL=…\nSTRIPE_KEY=…'}
        value={appEnvText}
        onChange={(e) => setAppEnvText(e.target.value)}
        disabled={submitting}
      />
      {envParsed.error ? (
        <Box role="alert" px="12px" py="8px" borderRadius="6px"
          bg="danger.subtle" border="1px solid" borderColor="danger.solid">
          <Text textStyle="caption" color="danger.solid">{envParsed.error}</Text>
        </Box>
      ) : envParsed.reserved.length > 0 ? (
        <Box role="status" aria-live="polite" px="12px" py="8px" borderRadius="6px"
          bg="warning.subtle" border="1px solid" borderColor="warning.solid">
          <Text textStyle="caption" color="warning.solid">
            ⚠ <Code textStyle="codeSmall" color="warning.solid">{envParsed.reserved.join(', ')}</Code>{' '}
            {envParsed.reserved.length === 1 ? 'is' : 'are'} reserved by varic and won{'’'}t be applied.
          </Text>
        </Box>
      ) : null}
    </Field>
  )

  const modeTile = (mode: ExecutionMode, icon: ReactNode, title: string, desc: string) => {
    const active = executionMode === mode
    return (
      <Box as="button" onClick={() => setExecutionMode(mode)} aria-pressed={active}
        textAlign="left" cursor="pointer" borderRadius="11px" p="14px"
        border="1px solid" borderColor={active ? 'accent.solid' : 'border.default'}
        bg={active ? 'accent.subtle' : 'bg.canvas'}
        _hover={{ bg: active ? 'accent.subtle' : 'bg.hover' }}
        display="flex" flexDirection="column" gap="6px">
        <Flex align="center" gap="8px">
          <Flex as="span" color="accent.solid" align="center">{icon}</Flex>
          <Text fontSize="14px" fontWeight="600" color="fg.default">{title}</Text>
        </Flex>
        <Text textStyle="caption" color="fg.muted">{desc}</Text>
      </Box>
    )
  }

  return { nameField, repoField, editRepoField, folderField, envField, modeTile }
}

type ProjectFields = ReturnType<typeof buildFields>

export type { ProjectFields }
export { buildFields }
