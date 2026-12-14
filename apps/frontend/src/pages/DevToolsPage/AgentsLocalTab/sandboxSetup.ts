// Set up this computer's sandbox and wait for it: up to six minutes, or until it reports an error.
import { agentsLocalService as service } from '../../../services/agentsLocalService'
import type { SandboxStatus } from '../../../services/agentsLocalTypes'

export async function setUpSandbox(): Promise<SandboxStatus> {
  let s = await service.setupSandbox()
  for (let i = 0; i < 120 && !(s.image && s.ready) && !s.error; i++) {
    await new Promise(r => window.setTimeout(r, 3000))
    s = await service.sandbox()
  }
  return s
}
