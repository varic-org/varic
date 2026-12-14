// `agentModels.ts` loaded over a fake server: `rows` is what `/harnesses/` lists (AI Chat's
// catalog; a function of the project id lists per project), `held` what `heldProviders` answers. `asked` records each held-providers call.
import { fileURLToPath } from 'node:url'
import { load } from './hook_runtime.mjs'
import { loadTs } from './ts_bundle.mjs'

const DIR = fileURLToPath(new URL('../src/pages/DevToolsPage/AgentsLocalTab/', import.meta.url))

export async function agentModels({ rows = [], held = [], sources = {}, cloud = false, asked = [] } = {}) {
  return load(`${DIR}agentModels.ts`, {
    '../../../components/modelCatalog': await loadTs('../src/components/modelCatalog.ts'),
    '../../../components/ModelPicker/catalog': { UNTESTED: 'untested' },
    '../../../components/ConnectProvider/held': { heldProviders: async (...a) => { asked.push(a); return held }, teamServerHeld: async () => false },
    '../../../providers/registry': await loadTs('../src/providers/registry.ts'),
    '../../../utils/keyLookup': await loadTs('../src/utils/keyLookup.ts'),
    '../../../services': { devtoolsService: {
      listHarnesses: async projectId => ({ models: typeof rows === 'function' ? await rows(projectId) : rows, key_sources: sources, team_workspace: { id: 1, name: 'Acme' } }),
      thisComputer: async () => ({ team: { online: true } }),
    } },
    '../../../services/agentsLocalService': { onBox: () => cloud },
  })
}
