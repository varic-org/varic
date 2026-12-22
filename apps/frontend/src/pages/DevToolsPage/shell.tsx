// The page's element tree. A plain function, not a component, so React sees one tree
// between the page shell and the content it draws.

import { X } from '@varic/ui/icons'
import { Box, Flex, Text, Button } from '@varic/ui'
import { PageShellSimple } from '../../design-system'
import { CredentialCaveatToast } from './CredentialCaveatToast'
import { WorkstreamChat } from './WorkstreamChat'
import { Rail } from './Rail'
import { renderCapabilityPanel } from './capabilityPanels'
import type { ShellArgs } from './shellTypes'

function renderShell({
  inRoom, inCapability, capabilityTab, leaveProject, goHome,
  selectCapability, actionError, setActionError, projectId,
  credentialCaveat, dismissCredentialCaveat,
  streams, streamsReady, fetchStreams, isLocal,
  searchParams, runParam, selectedStreamObj, selectStream, chatTabEl,
  onboardingRail, onboardingPanel, boxDot, needsModel,
}: ShellArgs) {
  return (
    <PageShellSimple>
      {/* Body: ONE icon rail (the workspace's or the project's — Rail.tsx) + content (a
          capability, or a workstream). */}
      <Flex direction="row" flex="1" minHeight="0" position="relative">
        <Rail projectId={projectId} active={inCapability ? capabilityTab : null} onSelect={selectCapability}
          onLeaveProject={leaveProject} onboardingRail={onboardingRail} boxDot={boxDot} />

        {onboardingPanel}

        {/* A workstream action's failure: stays until dismissed. */}
        {actionError && (
          <Flex
            role="alert"
            position="fixed"
            bottom="24px"
            right="24px"
            zIndex={9999}
            bg="danger.subtle"
            border="1px solid"
            borderColor="danger.solid"
            borderRadius="8px"
            px="14px"
            py="10px"
            align="center"
            gap="10px"
            boxShadow="md"
            maxW="340px"
          >
            <Text fontSize="13px" color="fg.default" flex="1">
              {actionError}
            </Text>
            <Button
              variant="plain"
              onClick={() => setActionError(null)}
              color="fg.muted"
              cursor="pointer"
              px="2px"
              flexShrink={0}
              aria-label="Dismiss error"
              _hover={{ color: 'fg.default' }}
            >
              <X size={12} />
            </Button>
          </Flex>
        )}

        <CredentialCaveatToast
          caveat={credentialCaveat}
          onDismiss={dismissCredentialCaveat}
          onOpen={(tab, section) => selectCapability(tab, section)}
        />

        {/* Content area */}
        <Box flex="1" overflow="clip" minWidth="0" display="flex" flexDirection="column">
          {/* A workstream is a project's: which one is open is known only once they are read. */}
          {!inRoom || projectId === null ? renderCapabilityPanel({
            capabilityTab, projectId, chatTabEl, streams, streamsReady, selectStream,
            fetchStreams, isLocal, needsModel, selectCapability, runParam, searchParams,
          }) : selectedStreamObj ? (
            <WorkstreamChat key={selectedStreamObj.id} projectId={projectId} stream={selectedStreamObj} streams={streams} onSelect={selectStream} onError={setActionError} onBack={goHome} onRefresh={fetchStreams} />
          ) : null}
        </Box>
      </Flex>
    </PageShellSimple>
  )
}

export { renderShell }
