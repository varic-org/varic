// The field builders. Plain render functions, not components — React reconciles
// the returned trees exactly as it did when they were closures in the component. The
// state object is destructured back into the same local names so every body below is
// byte-identical to the single-file original.
import { Badge, Box, Button, Code, Field, Flex, Input, Text, Textarea } from '@varic/ui'
import type { ProjectModalState } from './state'

function buildFields(s: ProjectModalState) {
  const {
    name, setName, nameError, nameInputRef, submitting, setNameTouched,
    gitInitState, gitInitError, folderPath, folderIsGit, folderBasename,
    handlePickFolder, handleInitGit,
    appEnvText, setAppEnvText, envParsed,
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

  return { nameField, folderField, envField }
}

type ProjectFields = ReturnType<typeof buildFields>

export type { ProjectFields }
export { buildFields }
