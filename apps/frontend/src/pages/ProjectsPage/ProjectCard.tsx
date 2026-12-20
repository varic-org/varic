import { useNavigate, useLocation } from 'react-router-dom'
import { Badge, Box, Flex, Text, Button, Menu, MenuContent, MenuItem, MenuTrigger } from '@varic/ui'
import { MoreVertical } from '@varic/ui/icons'
import type { Project } from '../../services/devtoolsService'
import { openProjectUrl } from '../../utils/deepLink'
import { agentsLine, credentialsPath, projectMenu } from '../../utils/cloudProjects'
import type { CardAction } from '../../utils/cloudProjects'

// A folder on this computer, its home directory written `~`.
const homeAsTilde = (path: string) => path.replace(/^(\/Users\/[^/]+|\/home\/[^/]+|[A-Za-z]:\\Users\\[^\\]+)(?=$|[/\\])/, '~')
const folderSplit = (path: string) => { const i = Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\'), 0); return [path.slice(0, i), path.slice(i)] }

/** The folder, home as ~, cut in the middle when long so the folder's own name stays in view. */
function FolderLine({ path }: { path: string }) {
  const [head, tail] = folderSplit(homeAsTilde(path))
  return (
    <Flex textStyle="codeSmall" color="fg.muted" mb="8px" minW="0" title={path}>
      <Text as="span" truncate flexShrink={1}>{head}</Text>
      <Text as="span" flexShrink={0} whiteSpace="nowrap">{tail}</Text>
    </Flex>
  )
}

const LABEL: Record<CardAction, string> = { edit: 'Edit', credentials: 'Credentials', delete: 'Delete' }

interface ProjectCardProps {
  project: Project
  onEdit?: (project: Project) => void
  onDelete?: (project: Project) => void
}

export function ProjectCard({ project, onEdit, onDelete }: ProjectCardProps) {
  const navigate = useNavigate()
  // This list is also where /devtools sends someone who deep-linked without a project
  // (utils/deepLink.ts). If it is carrying that ask, opening a project resumes it;
  // on a list nobody was redirected to there is nothing to carry.
  const { search } = useLocation()

  const handleNavigate = () => navigate(openProjectUrl(project.id, search))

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
  const handleCredentialsClick = () => navigate(credentialsPath(project.id))

  const menu = projectMenu(project.is_owner !== false)
  const act: Record<CardAction, () => void> = {
    edit: () => onEdit?.(project),
    credentials: handleCredentialsClick,
    delete: () => onDelete?.(project),
  }

  return (
    <Box
      position="relative"
      px="20px"
      py="16px"
      bg="bg.surface"
      border="1px solid"
      borderColor="border.default"
      borderRadius="10px"
      borderLeft="4px solid"
      borderLeftColor="accent.solid"
      transition="background 0.15s ease, box-shadow 0.15s ease"
      _hover={{ bg: 'bg.hover', boxShadow: 'md' }}
      display="flex"
      flexDirection="column"
    >
      {/* Top bar: Title and menu button */}
      <Flex justify="space-between" align="flex-start" mb="8px" pr="4px">
        <Box flex="1" minW="0">
          <Flex align="center" gap="8px" mb="4px">
            {/* The whole card opens the project — through this one named button, whose
                ::after stretches over the card. */}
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
            {project.is_owner === false && <Badge tone="neutral">Shared</Badge>}
          </Flex>
          {project.github_repo ? (
            <Text textStyle="caption" color="fg.muted" mb="8px" truncate title={project.github_repo}>
              {project.github_repo}
            </Text>
          ) : project.folder && (
            <FolderLine path={project.folder} />
          )}
          {agents && (
            <Text textStyle="caption" color="fg.muted" mb="8px">
              {agents}
            </Text>
          )}
        </Box>

        {/* The 3-dot menu, on the design system's Menu: it carries the menu roles, the
            arrow keys and Escape. What it offers is `projectMenu`'s answer. */}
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
