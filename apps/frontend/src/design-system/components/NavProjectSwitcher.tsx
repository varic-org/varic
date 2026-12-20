import { useEffect, useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { Box, Button, Flex, Menu } from '@varic/ui'
import { ChevronDown, Check } from '@varic/ui/icons'
import { colors } from '..'
import { devtoolsService } from '../../services'
import type { Project } from '../../services/devtoolsService'
import { projectHref } from '../../pages/DevToolsPage/tabs'


// Project context in the global header: "<name> ▾" opens a Menu of the user's
// projects (current one checked) + "← All projects". Rendered by Nav only when the route carries a project_id.
export default function NavProjectSwitcher({ projectId }: { projectId: number }) {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const [projects, setProjects] = useState<Project[] | null>(null)

  useEffect(() => {
    let cancelled = false
    devtoolsService.listProjects()
      .then((list) => { if (!cancelled) setProjects(list) })
      .catch(() => {}) // silent: the header simply shows no project context
    return () => { cancelled = true }
  }, [])

  const current = projects?.find((p) => p.id === projectId)
  if (!current) return null

  return (
    <Flex align="center" gap="10px" minW="0">
      <Menu>
        <Menu.Trigger asChild>
          <Button
            variant="plain"
            title="Switch project"
            font="body"
            fontSize="13px"
            fontWeight={600}
            px="10px"
            py="5px"
            borderRadius="6px"
            display="inline-flex"
            alignItems="center"
            gap="6px"
            minW="0"
            color={colors.text}
            _hover={{ bg: colors.sectionBg }}
          >
            <Box as="span" truncate>{current.name}</Box>
            <ChevronDown size={12} color={colors.muted} />
          </Button>
        </Menu.Trigger>
        <Menu.Content minW="220px">
          {projects!.map((p) => (
            <Menu.Item
              key={p.id}
              value={String(p.id)}
              fontWeight={p.id === projectId ? 600 : 400}
              onSelect={() => {
                if (p.id !== projectId) navigate(projectHref(p.id, searchParams.get('tab')))
              }}
            >
              <Flex as="span" align="center" justify="space-between" gap="10px" flex="1" minW="0">
                {p.name}
                {p.id === projectId && <Check size={12} color={colors.accent} />}
              </Flex>
            </Menu.Item>
          ))}
          <Menu.Separator />
          <Menu.Item value="all-projects" onSelect={() => navigate('/devtools/projects')}>
            ← All projects
          </Menu.Item>
        </Menu.Content>
      </Menu>
    </Flex>
  )
}
