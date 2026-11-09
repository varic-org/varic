import { useState, useEffect } from 'react'
import { Box, Flex, Text, Code, Button } from '@varic/ui'
import { devtoolsService } from '../../../services'

interface RunnerTokenPanelProps {
  projectId: number
}

// Self-hosted runner SETUP — the per-project token + start command. Live status,
// activity, and lifecycle controls moved to <RunnerPanel/> (the dedicated card above).
export default function RunnerTokenPanel({ projectId }: RunnerTokenPanelProps) {
  const [token, setToken] = useState<string | null>(null)
  const [loading, setLoading] = useState<boolean>(true)
  const [tokenCopied, setTokenCopied] = useState<boolean>(false)
  const [cmdCopied, setCmdCopied] = useState<boolean>(false)

  useEffect(() => {
    setLoading(true)
    devtoolsService.getRunnerToken(projectId)
      .then(r => setToken(r.token))
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [projectId])

  const copyText = (text: string, setFlag: (v: boolean) => void) => {
    navigator.clipboard.writeText(text).then(() => {
      setFlag(true)
      setTimeout(() => setFlag(false), 1500)
    }).catch(console.error)
  }

  return (
    <Box
      border="1px solid"
      borderColor="border.default"
      borderRadius="8px"
      p="14px 16px"
      bg="bg.subtle"
      display="flex"
      flexDirection="column"
      gap="10px"
    >
      <Text
        textStyle="caption"
        fontSize="11px"
        color="fg.muted"
        textTransform="uppercase"
        letterSpacing="0.06em"
      >
        Run on your own machine
      </Text>

      {loading ? (
        <Text textStyle="bodySmall" color="fg.muted">Loading...</Text>
      ) : (
        <>
          <Flex alignItems="center" gap="10px" flexWrap="wrap">
            <Text textStyle="caption" fontSize="12px" color="fg.muted" flexShrink={0} minWidth="110px">
              Token
            </Text>
            <Code textStyle="code" fontSize="12px" color="fg.default" wordBreak="break-all">
              {token ?? '—'}
            </Code>
            <Button
              variant="outline"
              size="sm"
              ml="8px"
              flexShrink={0}
              onClick={() => token && copyText(token, setTokenCopied)}
            >
              {tokenCopied ? 'Copied!' : 'Copy'}
            </Button>
          </Flex>

          <Flex alignItems="center" gap="10px" flexWrap="wrap">
            <Text textStyle="caption" fontSize="12px" color="fg.muted" flexShrink={0} minWidth="110px">
              Start Command
            </Text>
            <Code textStyle="code" fontSize="12px" color="fg.default">
              {`varic-runner start --token ${token ?? '<TOKEN>'}`}
            </Code>
            <Button
              variant="outline"
              size="sm"
              ml="8px"
              flexShrink={0}
              onClick={() => token && copyText(`varic-runner start --token ${token}`, setCmdCopied)}
            >
              {cmdCopied ? 'Copied!' : 'Copy'}
            </Button>
          </Flex>
        </>
      )}
    </Box>
  )
}
