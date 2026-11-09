// The providers a scope holds a login for — a project's own status, else its workspace's keys,
// sign-ins and My model — as AI Chat's model picker and an agent's read them. These are the
// scope's OWN (on the desktop: just me); the team's come as key sources (`teamServerHeld` for its
// My model, which the server's sources never name). `signIns` false: a Claude subscription or
// ChatGPT sign-in does not count (an agent in the cloud cannot spend one). undefined when there
// is no scope to ask.
import { devtoolsService } from '../../services'
import { endpointService } from '../../services/endpointService'
import { hasTeamBridge, teamService } from '../../services/teamService'
import { connectedProvidersFrom } from '../ModelPicker/catalog'
import { workspaceProviders } from '.'

export function heldProviders(projectId: number | null, workspaceId: number | null, signIns = true): Promise<string[] | undefined> {
  if (projectId !== null) {
    return devtoolsService.getCredentialStatus(projectId)
      .then(s => connectedProvidersFrom(signIns ? s : { ...s, subscription_set: false, chatgpt_account: '' }))
  }
  if (workspaceId !== null) {
    const server = endpointService.get({ workspaceId }).then(s => s.connected, () => false)
    return Promise.all([devtoolsService.getWorkspaceKeys(workspaceId), server])
      .then(([k, on]) => [...workspaceProviders(signIns ? k : { ...k, keys: k.keys.filter(x => x.provider !== 'subscription'), chatgpt_account: '' }),
        ...(on ? ['endpoint'] : [])])
  }
  return Promise.resolve(undefined)
}

/** Whether the team holds a My model, in the desktop app with no project open (the shell's read). */
export function teamServerHeld(projectId: number | null): Promise<boolean> {
  return projectId === null && hasTeamBridge() ? teamService.server().then(s => !!s.data?.connected, () => false) : Promise.resolve(false)
}
