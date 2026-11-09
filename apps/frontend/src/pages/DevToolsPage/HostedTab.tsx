import { useCallback, useEffect, useState } from 'react'
import { Box, Button, Flex, Text } from '@varic/ui'
import { currentLook, openCloud, withLook } from '../../utils/cloudProjects'
import { PageSkeleton } from './PageSkeleton'

// A team page in the desktop app: the hosted server's own, opened over this one. Until it is
// up this page is what shows — a skeleton, never an empty content area; when it cannot open
// (offline, signed out) the sentence says why and what still works.
export default function HostedTab({ path }: { path: string }) {
  const [error, setError] = useState('')
  const show = useCallback(() => {
    const open = window.varic?.openCloud
    if (!open) return
    setError('')
    void openCloud(open, withLook(path, currentLook(document.documentElement))).then(setError)
  }, [path])
  useEffect(show, [show])
  if (!error) return <PageSkeleton />
  return (
    <Box h="100%" display="flex" alignItems="center" justifyContent="center" p="40px">
      <Flex direction="column" align="center" gap="10px" maxW="520px" m="auto" textAlign="center"
        bg="bg.subtle" border="1px solid" borderColor="border.default" borderRadius="10px" p="28px 32px">
        <Text textStyle="body" fontWeight={700} color="fg.default">Needs your Varic server</Text>
        <Text role="alert" textStyle="bodySmall" color="fg.muted" lineHeight="1.6">{error}</Text>
        <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6">
          Projects, AI Chat and your own keys and agents on this computer keep working.
        </Text>
        <Button variant="outline" size="sm" onClick={show}>Try again</Button>
      </Flex>
    </Box>
  )
}
