// The inspector's "Posts to": the Slack and Teams channels the agent posts in without asking.
import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Box, Button, Flex, Text, VendorMark } from '@varic/ui'
import { Plus, X } from '@varic/ui/icons'
import { onBox } from '../../../../services/agentsLocalService'
import type { LocalAgent, PostChannel } from '../../../../services/agentsLocalTypes'
import { pageHandle } from '../../../../components/SlackConnect/useSlack'
import { INTEGRATIONS_PATH, isTeamsChannel } from '../../../../components/TeamsConnect/model'
import { agentScope } from '../agentScope'
import { useNeedFix } from '../TemplateGallery/Needs'
import { ChannelSelect, RefreshChannels, useTriggerSlack, useTriggerTeams } from '../triggerSlack'
import { SMALL, Section } from './parts'
import { postsLine, postsSaid } from './postsLine'

const APP = { slack: 'Slack', teams: 'Teams' } as const

interface PostsToProps {
  agent: LocalAgent
  onSave: (posts_to: PostChannel[]) => Promise<boolean>
}

export function PostsTo({ agent, onSave }: PostsToProps) {
  const navigate = useNavigate()
  const slack = useTriggerSlack(agent.project_id, agent.workspace_id ?? null)
  const teams = useTriggerTeams(agent.project_id, agent.workspace_id ?? null)
  const again = () => { void slack.refresh(); void teams.reload() }
  const { run, dialog } = useNeedFix({ scope: agentScope(agent), runs: onBox() ? 'cloud' : 'computer', onRecheck: again, onConnected: again })
  const [adding, setAdding] = useState(false)
  const picker = useRef<HTMLDivElement>(null)
  const addButton = useRef<HTMLButtonElement>(null)
  useEffect(() => { if (adding) picker.current?.querySelector('input')?.focus() }, [adding])
  const list = agent.posts_to ?? []
  const teamsCan = !!teams.connection?.available
  const known = slack.connection !== null || !!slack.error
  const nowhere = known && !slack.connection?.connected && !teams.connection?.connected
  const ready = slack.ready || teams.ready
  const apps = teamsCan ? 'Slack or Teams' : 'Slack'
  const add = (id: string, name: string) => {
    if (!id) return
    setAdding(false)
    addButton.current?.focus()
    void onSave([...list, { app: isTeamsChannel(id) ? 'teams' : 'slack', id, name }])
  }
  const aside = list.length ? `${list.length} channel${list.length === 1 ? '' : 's'}` : nowhere ? 'Nowhere yet' : agent.approvals === 'all' ? 'Any channel' : 'Asks each time'
  return <Section title="Posts to" aside={aside}>
    <Text px="8px" {...SMALL}>{nowhere && !list.length ? `Connect ${apps} so it has somewhere to post.` : postsSaid(list.length, agent.approvals).replace('Slack or Teams', apps)}</Text>
    {list.map(p => <Flex key={`${p.app}${p.id}`} align="center" gap="10px" px="8px" minH="34px">
      <VendorMark id={p.app} size={20} tone="brand" />
      <Text flex="1" minW="0" truncate fontSize="13.5px" fontWeight={500}>{postsLine(p)}</Text>
      <Text fontSize="12px" color="fg.muted">{APP[p.app]}</Text>
      <Button variant="ghost" size="sm" minW="28px" px="0" aria-label={`Remove ${postsLine(p)}`} onClick={() => void onSave(list.filter(x => x !== p))}><X size={13} /></Button>
    </Flex>)}
    {nowhere ? <Flex gap="6px" wrap="wrap" px="8px">
      <Button size="sm" variant="outline" onClick={() => run.slack()}>Connect Slack</Button>
      {teamsCan && <Button size="sm" variant="outline" onClick={() => run.teams()}>Connect Teams</Button>}
    </Flex> : adding ? <Box ref={picker} px="8px" onKeyDown={e => { if (e.key === 'Escape') { setAdding(false); addButton.current?.focus() } }}>
      <ChannelSelect connection={slack.connection} ready={slack.ready} teams={teams.ready ? teams.connection : null} teamsCan={teamsCan}
        bot={slack.connection?.bot_user || pageHandle()} anywhere={false} skip={list.map(p => p.id)} onChange={add} />
      <Flex align="center" gap="6px" wrap="wrap" mt="6px">
        <Text {...SMALL}>Not listed? Add @{slack.connection?.bot_user || pageHandle()} to the channel{teams.ready ? ' or team' : ''}, then refresh.</Text>
        <RefreshChannels slack={{ refreshing: slack.refreshing || teams.refreshing, refresh: async () => { await Promise.all([slack.refresh(), teams.reload()]) } }} />
        <Button size="sm" variant="ghost" onClick={() => setAdding(false)}>Cancel</Button>
      </Flex>
    </Box> : ready ? <Box px="8px"><Button ref={addButton} size="sm" variant="outline" onClick={() => setAdding(true)}><Plus size={14} />Add {apps} channel</Button></Box>
      : known && <Text px="8px" {...SMALL} color="warning.solid">{slack.error || `${teams.connection?.connected ? 'Slack and Teams are' : 'Slack is'} not listening.`}{' '}
        <Button variant="link" size="sm" fontSize="12px" onClick={() => navigate(INTEGRATIONS_PATH)}>Fix in Integrations</Button></Text>}
    {dialog}
  </Section>
}
