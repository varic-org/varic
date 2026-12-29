// An approval card in plain words: the question it asks, why Varic is asking, and a caption for
// the exact text shown under them. Worked out here from what the run sent (tool, text, why).

const READS = ['read', 'ls', 'grep', 'find', 'glob']
const EDITS = ['edit', 'write', 'apply_patch', 'multiedit', 'notebookedit']
const SHELLS = ['bash', 'shell', 'exec_command', 'local_shell', 'powershell']
const WEBS = ['webfetch', 'websearch', 'web']

const REASONS: Record<string, string> = {
  'outside the working folder': 'This is outside the project folder.',
  'runs on another computer': 'This runs on another computer, over ssh.',
  'may change something on another computer': 'This may change something on another computer, over ssh.',
  'publishes commits': 'This sends your changes to the shared repository.',
  'rewrites shared history': 'This overwrites history other people may rely on. Hard to undo.',
  'deletes files recursively': 'This deletes a folder and everything in it.',
  'deletes the repository': "This deletes the project's whole history.",
  'secrets file': 'This file usually holds passwords or keys.',
  'private key': 'This file is a private key.',
  'publishes a package': 'This publishes a package for anyone to install.',
  'runs a downloaded script': 'This downloads a script from the internet and runs it.',
  'acts on GitHub': 'This changes something on GitHub.',
  'changes something on GitHub': 'This changes something on GitHub.',
  'runs the agent again and again': 'This will keep running on a schedule.',
  'starts reading every message in a channel': 'The AI will read every message in that channel.',
  'posts in a channel not on its list': 'This channel isn’t on the agent’s list.',
  'codex asks for more access than its sandbox': 'This needs more access than the AI normally has.',
  'your rule': 'You asked to be checked with on this.',
  'changes a file': 'You are asked before the AI changes a file.',
  'runs a command': 'You are asked before the AI runs a command.',
}
const UNCHECKED = 'Varic could not check what this changes.'

/** Why Varic asks, as a sentence. What follows a `;` is how it was decided, never shown. */
export function reasonWords(why = ''): string {
  const said = why.split(';')[0].trim()
  if (said.startsWith('cannot tell') || said.startsWith('too deeply nested')) return UNCHECKED
  return REASONS[said] ?? 'Varic checks with you before this.'
}

/** A path as a person says it: the name, and the folder with home as `~`. */
function place(path: string) {
  const parts = path.replace(/[\\/]+$/, '').split(/[\\/]/)
  const name = parts.pop() || path
  const folder = parts.join('/').replace(/^\/(?:Users|home)\/[^/]+/, '~').replace(/^[A-Za-z]:\/Users\/[^/]+/, '~')
  return folder ? `${name} in ${folder || '/'}` : name
}

/** A post's card: its first line names the app and the channel, the rest is the message. */
const POST = /^(?:slack|teams): post (.+)\n/

export interface AskWords { question: string; reason: string; caption: string }

export function askWords(tool: string, text: string, why?: string): AskWords {
  const reason = reasonWords(why)
  const kind = tool.toLowerCase().replace(/^mcp__\w+?__/, '')
  const files = text.split('\n').filter(l => l.startsWith('file:')).map(l => l.slice(5))
  const verb = READS.includes(kind) ? 'read' : 'change'
  if (text.startsWith('github:')) return { question: 'Let the AI make a change on GitHub?', reason, caption: 'What it will do' }
  if (text.startsWith('schedule:')) return { question: 'Let the AI set a repeating schedule?', reason, caption: 'What it will do' }
  const post = POST.exec(text)
  if (post) return { question: `Let the AI post in ${post[1]}?`, reason, caption: 'The message' }
  if (text.startsWith('slack:')) return { question: 'Let the AI watch a Slack channel?', reason, caption: 'What it will do' }
  if (SHELLS.includes(kind)) return { question: 'Let the AI run this command?', reason, caption: 'The command' }
  if (files.length > 1) return { question: `Let the AI ${verb} ${files.length} files?`, reason, caption: 'Files' }
  if (files.length === 1 && (READS.includes(kind) || EDITS.includes(kind)))
    return { question: `Let the AI ${verb} ${place(files[0])}?`, reason, caption: 'Full path' }
  if (WEBS.includes(kind)) {
    const host = /^(?:\w+:\/\/)?([^/\s]+)/.exec(text.replace(/^\w+:\s+/, ''))?.[1]
    return { question: host ? `Let the AI open ${host}?` : 'Let the AI search the web?', reason, caption: 'Address' }
  }
  return { question: 'Let the AI do this?', reason, caption: 'What it will do' }
}

const SERVER = 'server:'
const POSTS = /^post:\w+:/

/** What "always" allows from now on, on the button: every edit, posts in a channel,
 *  looking on a server, or commands of the card's kinds. */
export function alwaysWords(kinds?: string[]): string {
  if (!kinds?.length) return 'Always allow this'
  if (kinds.includes('edit')) return 'Allow all edits'
  if (POSTS.test(kinds[0])) return `Always allow posts in ${kinds[0].replace(POSTS, '')}`
  const servers = kinds.filter(k => k.startsWith(SERVER)).map(k => k.slice(SERVER.length))
  const names = kinds.filter(k => !k.startsWith(SERVER))
  const said = [names.length && `${names.join(', ')} commands`, servers.length && `read-only commands on ${servers.join(', ')}`]
  return `Always allow ${said.filter(Boolean).join(' and ')}`
}

/** The exact text under the question: a lone file is shown as its path, a post as
 *  its message. */
export const exactText = (text: string) => text.replace(POST, '').split('\n').map(l => l.startsWith('file:') ? l.slice(5) : l).join('\n')
