// The props shape and the two module-scope constants. Imports nothing else from the
// family, so state/fields/steps can all share it without a cycle.
import type { EndpointIn } from '../../../services/endpointTypes'
import type { AiScope } from './aiScope'

interface ProjectModalProps {
  isOpen: boolean
  onClose: () => void
  // Returns the create result so the modal can render a failure INLINE (5e — fix
  // the not-a-git-repo error leaking to the background page). `void`/ok closes.
  onSubmit: (
    name: string, githubRepo: string, anthropicKey?: string,
    rulebookEnabled?: boolean, harnessId?: string,
    oauthToken?: string, folderPath?: string, appEnv?: Record<string, string>,
    providerKeys?: Record<string, string>,
    // Sent beside `rulebook_enabled`: the project starts working out how to run itself.
    setupEnabled?: boolean,
    // How the project pays for Claude ('subscription' | 'api_key').
    modelAccess?: string,
    // "My model": the server the wizard tested, stored once the project exists — on it, or on
    // its workspace (`aiScope`) — the same post-create write as the variables and vendor keys.
    myModel?: EndpointIn,
    // Whose the AI connected here is (R616): the workspace's — its keys, server and, with none
    // chosen yet, its default AI are written there — or this project's alone. 'project' when
    // the draft holds no AI, so nothing changes hands.
    aiScope?: AiScope,
    // With 'workspace': the workspace the wizard NAMED ("for the Acme team") — the same read,
    // so the one the user was told is the one written to (and, on this computer, created in).
    workspaceId?: number,
  ) => void | Promise<{ ok: boolean; error?: string } | void>
  // Present means "this is an edit": a rename. The repository changes in project Settings.
  initialValues?: { id: number; name: string }
}

// HOST capability only: is the Electron preload bridge here (native folder picker,
// pending-credential slots)? There the workspace is personal and a new project is a folder on
// this computer; anywhere else it is a team project with a repository.
const hasDesktopBridge = typeof window !== 'undefined' && !!window.varic

export type { ProjectModalProps }
export { hasDesktopBridge }
