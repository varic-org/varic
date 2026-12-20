import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Grid, Text } from '@varic/ui'
import PageShellSimple from '../../design-system/components/PageShellSimple'
import { NEW_CLOUD_WORKSPACE_PATH } from '../WorkspaceSwitcher'
import { Face, Faces, Scene } from './faces'
import { welcomeAnswered } from './store'

/** The first launch, once: try it on this computer, or start with the team. */
export function Welcome() {
  const navigate = useNavigate()
  const half = { direction: 'column', align: 'flex-start', justify: 'center', px: { base: '28px', md: '44px', xl: '64px' }, py: '40px' } as const
  return (
    <PageShellSimple>
      <Grid flex="1" minH="0" overflowY="auto" templateColumns={{ base: '1fr', md: '1fr 1.5fr' }}>
        <Flex {...half}>
          <Face of="A" size={38} />
          <Text as="h2" textStyle="display" fontSize="34px" mt="14px">Just you, for now</Text>
          <Text textStyle="body" fontSize="16px" color="fg.muted" mt="8px" mb="22px">Or for good. It all works on this computer, no account needed.</Text>
          <Button variant="outline" onClick={welcomeAnswered}>Start local</Button>
        </Flex>
        <Flex {...half} bg="accent.subtle">
          <Faces size={38} />
          <Text as="h2" textStyle="display" fontSize="34px" mt="14px">Bring everyone together</Text>
          <Text textStyle="body" fontSize="16px" color="fg.muted" mt="8px" mb="22px">A shared space for my whole team, running agents together.</Text>
          <Box mb="22px" maxW="100%"><Scene n={0} /></Box>
          <Button onClick={() => { welcomeAnswered(); navigate(NEW_CLOUD_WORKSPACE_PATH) }}>Start with my team</Button>
        </Flex>
      </Grid>
    </PageShellSimple>
  )
}
