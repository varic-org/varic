// Project settings › Branches & PRs — read-only. It is set once for the workspace (Workspace
// settings › Branches & PRs) and every project inherits it; there is no per-project override.

import { useNavigate } from 'react-router-dom'
import { Badge, Box, Button, Code, Flex, Text } from '@varic/ui'

export const WORKSPACE_NAMING_HREF = '/devtools?tab=settings&section=naming'

interface Props {
  branch: string
  prTitle: string
  commit: string
}

export function NamingInherited({ branch, prTitle, commit }: Props) {
  const navigate = useNavigate()
  const rows: [string, string][] = [
    ['Branch name', branch || 'varic’s default'],
    ['Pull request title', prTitle || 'varic’s default'],
    ['Commit message', commit || 'varic’s default'],
  ]
  return (
    <Box maxW="640px">
      <Flex align="center" gap="6px" wrap="wrap" mb="16px">
        <Text textStyle="bodySmall" color="fg.muted">Set once for the whole workspace.</Text>
        <Button variant="ghost" size="sm" color="accent.solid" onClick={() => navigate(WORKSPACE_NAMING_HREF)}>
          Edit in workspace settings
        </Button>
      </Flex>
      <Box border="1px solid" borderColor="border.default" borderRadius="lg">
        {rows.map(([label, value], i) => (
          <Flex key={label} align="center" gap="12px" px="14px" py="10px"
            borderTop={i ? '1px solid' : undefined} borderColor="border.default">
            <Text textStyle="label" color="fg.muted" w="140px" flexShrink={0}>{label}</Text>
            <Code textStyle="codeSmall" color="fg.default" flex="1" minW="0" overflow="hidden"
              textOverflow="ellipsis" whiteSpace="nowrap" title={value}>{value}</Code>
            <Badge tone="neutral" size="sm" shape="pill">From workspace</Badge>
          </Flex>
        ))}
      </Box>
    </Box>
  )
}
