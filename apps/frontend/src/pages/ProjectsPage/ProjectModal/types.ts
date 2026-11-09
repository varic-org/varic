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
    name: string, githubRepo: string, githubToken?: string, anthropicKey?: string,
    rulebookEnabled?: boolean, executionMode?: string, harnessId?: string,
    oauthToken?: string, folderPath?: string, appEnv?: Record<string, string>,
    providerKeys?: Record<string, string>,
    // The GitHub grant THIS wizard session authorized, carried out to the post-create
    // `link-repo` because that call happens after the modal has done its job. A user may
    // hold several grants (D2), so "the account this user has" is not an answer any more —
    // the wizard has to hand over the one its own consent screen produced.
    githubConnectId?: string,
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
  // `id` is what makes edit mode able to ask about GitHub at all: the grant a project spends
  // is resolved server-side FROM THE PROJECT (`project_id`), and `link-repo` needs it too.
  // Its presence is still what says "this is an edit" — the field is required, not optional,
  // so a caller cannot open the edit panel without naming the project it edits.
  //
  // `hosted`: a cloud project edited from the desktop app's list. Its id is the HOSTED
  // server's, so nothing here may ask this page's own backend about it — the panel is the
  // name alone, and its repository is changed in the project's Integrations on that server.
  initialValues?: { id: number; name: string; github_repo: string; hosted?: boolean }
  /** The desktop app: a CLOUD project is created on the hosted side, so the wizard asks "How
   *  it runs" first and Cloud leaves through this. Resolves '' when the hosted wizard took
   *  over, else the sentence to show. Absent on the web, where every create is a cloud one. */
  onCloud?: () => Promise<string>
}

type ExecutionMode = 'local' | 'cloud'

const GITHUB_REPO_REGEX = /^[\w.-]+\/[\w.-]+$/
// HOST capability only: is the Electron preload bridge here (native folder picker,
// pending-credential slots)? There a new project runs on this computer; anywhere else it
// is a cloud project.
const hasDesktopBridge = typeof window !== 'undefined' && !!window.varic

export type { ProjectModalProps, ExecutionMode }
export { GITHUB_REPO_REGEX, hasDesktopBridge }
