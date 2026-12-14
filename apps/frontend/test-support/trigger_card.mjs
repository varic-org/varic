// The trigger card (AgentsLocalTab/Inspector/TriggerCard.tsx) loaded with test-support/hook_runtime.mjs:
// its pure helpers real, the trigger service the test's own. Its fields (TriggerFields) stay an
// element: `fields(h)` is that element, whose props the card reads and sets.
import { fileURLToPath } from 'node:url'
import { all, load, mount } from './hook_runtime.mjs'

const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))
const errors = { extractError: (_e, fallback) => fallback }

export async function loadTriggerCard(service) {
  const up = { '../../../services/agentsTriggerService': { agentsTriggerService: service }, '../../../utils/apiError': errors }
  const presentation = await load(`${DIR}triggerPresentation.ts`)
  const modules = {
    '../../../../services/agentsTriggerService': { agentsTriggerService: service },
    '../../../../services/agentsLocalService': { onBox: () => false },
    '../../../../utils/apiError': errors,
    '../../../../components/SlackConnect/model': { handle: (s, k) => s?.bot_user || (k === 'cloud' ? 'varic' : 'varic-local') },
    '../RulesCard': { APPROVALS: [{ value: 'ask', label: 'Ask me' }], APPROVALS_SAID: { ask: 'Asks.', auto: 'Auto.', all: 'All.' } },
    '../WebhookFields': await load(`${DIR}WebhookFields.tsx`),
    '../triggerConfig': await load(`${DIR}triggerConfig.ts`),
    '../triggerPresentation': presentation,
    '../triggerSlack': await load(`${DIR}triggerSlack.tsx`, up),
    '../threadParts': { SCHEDULED_CHECK: 'Scheduled check' },
  }
  return (await load(`${DIR}Inspector/TriggerCard.tsx`, modules)).TriggerCard
}

/** A mounted card: `agents` 1 Alpha and 2 Beta unless given. */
export async function mountCard(service, props = {}) {
  const TriggerCard = await loadTriggerCard({ list: async () => [], slack: async () => ({ connected: false }), ...service })
  const h = mount(TriggerCard, { agentId: 1, agents: [{ id: 1, name: 'Alpha', project_id: 2 }, { id: 2, name: 'Beta', project_id: 2 }],
    bot: 'varic', onClose() {}, onChanged() {}, onDeleted() {}, onRun() {}, ...props })
  await h.settle()
  return h
}

export const fields = h => all(h.tree, 'TriggerFields')[0]

/** What the card's fields show: TriggerFields, and the schedule blanks inside it, rendered once. */
export function renderFields(h) {
  const f = fields(h)
  const shown = mount(f.type, f.props).tree
  return typeof shown?.type === 'function' && shown.type.name === 'ScheduleFields' ? mount(shown.type, shown.props).tree : shown
}
