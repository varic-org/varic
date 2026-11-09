import { useNavigate, useLocation } from 'react-router-dom'
import { Badge, Box, Flex, Text, Button, Menu, MenuContent, MenuItem, MenuTrigger } from '@varic/ui'
import { MoreVertical } from '@varic/ui/icons'
import type { Project } from '../../services/devtoolsService'
import { ExecutionModeBadge } from '../../design-system/components/ExecutionModeBadge'
import { isAppBackendHost, isLocalProject } from '../../utils/runnerStatus'
import { openProjectUrl } from '../../utils/deepLink'
import { agentsLine, cloudCredentialsPath, cloudProjectPath, projectMenu } from '../../utils/cloudProjects'
import type { CardAction } from '../../utils/cloudProjects'

const LABEL: Record<CardAction, string> = { open: 'Open', edit: 'Edit', credentials: 'Credentials', delete: 'Delete' }

interface ProjectCardProps {
  project: Project
  onEdit?: (project: Project) => void
  onDelete?: (project: Project) => void
  /** A cloud project in the desktop app's list: show the hosted side at this path. It opens
   *  there and its credentials are kept there; `onEdit` and `onDelete` change it there too. */
  onOpenCloud?: (path: string) => void
}

export function ProjectCard({ project, onEdit, onDelete, onOpenCloud }: ProjectCardProps) {
  const navigate = useNavigate()
  // This list is also where /devtools sends someone who deep-linked without a project
  // (utils/deepLink.ts). If it is carrying that ask, opening a project resumes it;
  // on a list nobody was redirected to there is nothing to carry.
  const { search } = useLocation()
  // A project that runs on someone's computer, seen on the WEB. Nothing here can
  // operate it — the card goes static (dashed border, no navigation, Delete only).
  const webLocal = isLocalProject(project.execution_mode) && !isAppBackendHost()

  const handleNavigate = () => {
    if (onOpenCloud) onOpenCloud(cloudProjectPath(project.id))
    else navigate(openProjectUrl(project.id, search))
  }

  // Format the date (updated_at or created_at)
  const formatDate = (dateString: string) => {
    const date = new Date(dateString)
    return date.toLocaleDateString('en-US', {
      month: 'short',
      day: 'numeric',
      year: date.getFullYear() !== new Date().getFullYear() ? 'numeric' : undefined,
    })
  }

  const displayDate = formatDate(project.updated_at || project.created_at)
  const agents = agentsLine(project)

  // R294: every "add a credential" path lands on the ONE surface that holds it. This used
  // to open a modal of its own with a second GitHub token field in it — the projects-list
  // half of the two-store defect. It navigates instead; nothing about a credential is
  // editable outside Integrations.
  const handleCredentialsClick = () => {
    if (onOpenCloud) onOpenCloud(cloudCredentialsPath(project.id))
    else navigate(`/devtools?project_id=${project.id}&tab=integrations&section=github`)
  }

  const menu = projectMenu({ cloud: !!onOpenCloud, owner: project.is_owner !== false, webLocal, canWrite: !!onEdit })
  const act: Record<CardAction, () => void> = {
    open: handleNavigate,
    edit: () => onEdit?.(project),
    credentials: handleCredentialsClick,
    delete: () => onDelete?.(project),
  }

  return (
    <Box
      position="relative"
      px="20px"
      py="16px"
      bg={webLocal ? undefined : 'bg.surface'}
      border={webLocal ? '1px dashed' : '1px solid'}
      borderColor="border.default"
      borderRadius="10px"
      borderLeft={webLocal ? undefined : '4px solid'}
      borderLeftColor={webLocal ? undefined : 'accent.solid'}
      transition={webLocal ? undefined : 'background 0.15s ease, box-shadow 0.15s ease'}
      _hover={webLocal ? undefined : { bg: 'bg.hover', boxShadow: 'md' }}
      display="flex"
      flexDirection="column"
    >
      {/* Top bar: Title and menu button */}
      <Flex justify="space-between" align="flex-start" mb="8px" pr="4px">
        <Box flex="1">
          <Flex align="center" gap="8px" mb="4px">
            {/* The whole card opens the project — through this one named button, whose
                ::after stretches over the card — except web+local: a browser cannot operate a
                desktop-local project, so static IS the affordance. */}
            {webLocal ? (
              <Text textStyle="h3">{project.name}</Text>
            ) : (
              <Button
                variant="plain"
                onClick={handleNavigate}
                aria-label={`Open project ${project.name}`}
                textStyle="h3"
                color="fg.default"
                p={0}
                h="auto"
                minH="auto"
                _after={{ content: '""', position: 'absolute', inset: 0, borderRadius: '10px' }}
              >
                {project.name}
              </Button>
            )}
            {/* Local/Cloud badge, in both hosts. The desktop list mixes the two; on the web
                a LOCAL badge marks the card that renders static below. */}
            <ExecutionModeBadge executionMode={project.execution_mode} />
            {project.is_owner === false && <Badge tone="neutral">Shared</Badge>}
          </Flex>
          {webLocal ? (
            <Text textStyle="caption" color="fg.muted" mb="8px">
              Runs locally on the desktop app
            </Text>
          ) : project.github_repo && (
            <Text textStyle="caption" color="fg.muted" mb="8px">
              {project.github_repo}
            </Text>
          )}
          {agents && (
            <Text textStyle="caption" color="fg.muted" mb="8px">
              {agents}
            </Text>
          )}
        </Box>

        {/* The 3-dot menu, on the design system's Menu: it carries the menu roles, the
            arrow keys and Escape. What it offers is `projectMenu`'s answer: a cloud card is a
            local one with Open in front; web+local reduces to Delete alone, because Edit and
            Credentials both act on state only the desktop can serve. */}
        {menu.length > 0 && (
          <Menu positioning={{ placement: 'bottom-end' }}>
            <MenuTrigger asChild>
              <Button
                variant="plain"
                title="Menu"
                aria-label={`Project actions for ${project.name}`}
                color="fg.muted"
                _hover={{ color: 'fg.default' }}
                px="8px"
                py="4px"
                fontSize="18px"
                lineHeight="1"
                flexShrink={0}
                mt="-4px"
                position="relative"
                zIndex={1}
              >
                <MoreVertical size={16} />
              </Button>
            </MenuTrigger>
            <MenuContent>
              {menu.map(action => (
                <MenuItem key={action} value={action} tone={action === 'delete' ? 'danger' : undefined} onClick={act[action]}>
                  {LABEL[action]}
                </MenuItem>
              ))}
            </MenuContent>
          </Menu>
        )}
      </Flex>

      {/* Date badge */}
      <Text font="mono" fontSize="11px" color="fg.muted" mt="auto" pt="8px">
        {displayDate}
      </Text>
    </Box>
  )
}
