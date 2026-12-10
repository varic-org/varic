import { ChevronLeft, Folder, Server, Terminal, Users } from '@varic/ui/icons'
import type { Tab } from './tabs'

// A terminal — "how to run this project" is, in the end, the commands that start it.
function TerminalIcon() {
  return <Terminal size={16} strokeWidth={1.5} />
}

function GridIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="3" width="7" height="7"></rect>
      <rect x="14" y="3" width="7" height="7"></rect>
      <rect x="3" y="14" width="7" height="7"></rect>
      <rect x="14" y="14" width="7" height="7"></rect>
    </svg>
  )
}

function ChatIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path>
    </svg>
  )
}

function SettingsIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <circle cx="12" cy="12" r="3"></circle>
      <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"></path>
    </svg>
  )
}

function AgentIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <rect x="4" y="8" width="16" height="12" rx="2"></rect>
      <path d="M12 8V4"></path><circle cx="12" cy="3" r="1"></circle>
      <circle cx="9" cy="13" r="1"></circle><circle cx="15" cy="13" r="1"></circle>
      <path d="M9 17h6"></path>
    </svg>
  )
}

function WorkflowIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <rect x="3" y="9" width="6" height="6" rx="1"></rect>
      <rect x="15" y="4" width="6" height="6" rx="1"></rect>
      <rect x="15" y="14" width="6" height="6" rx="1"></rect>
      <path d="M9 12h3a3 3 0 0 0 3-3v0"></path>
      <path d="M9 12h3a3 3 0 0 1 3 3v2"></path>
    </svg>
  )
}

function SkillIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <path d="M12 2 4 5v6c0 5 3.5 8 8 11 4.5-3 8-6 8-11V5z"></path>
      <path d="m9 11 2 2 4-4"></path>
    </svg>
  )
}

// The rail's Integrations mark, and — at 14/2, the toolbar's weight — the composer's
// Sources button, so the control and the page it lists wear the same glyph. Props default
// to the rail's own sizing, which is what keeps it a bare `() => JSX` for TAB_ICONS.
function PlugIcon({ size = 16, strokeWidth = 1.5 }: { size?: number; strokeWidth?: number } = {}) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={strokeWidth} strokeLinecap="round" strokeLinejoin="round">
      <path d="M9 2v6"></path><path d="M15 2v6"></path>
      <path d="M6 8h12v3a6 6 0 0 1-12 0z"></path><path d="M12 17v5"></path>
    </svg>
  )
}

// Chip outline with pins — a model that runs on hardware you can point at, which is the
// whole subject of the tab. Drawn here rather than pulled from `@varic/ui/icons` because
// lucide's `Cpu` is not in that curated set and this change may not touch `packages/ui`;
// five of this file's nine glyphs are already hand-drawn for the same reason.
function ModelsIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <rect x="7" y="7" width="10" height="10" rx="2"></rect>
      <path d="M10 3v3M14 3v3M10 18v3M14 18v3M3 10h3M3 14h3M18 10h3M18 14h3"></path>
    </svg>
  )
}

function RunnerIcon() {
  // Activity/heartbeat pulse — the runner's liveness, matches the panel's status dot.
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
      <polyline points="22 12 18 12 15 21 9 3 6 12 2 12"></polyline>
    </svg>
  )
}

// Boxes: the machines themselves.
function BoxesIcon() {
  return <Server size={16} strokeWidth={1.5} />
}

function ProjectsIcon() {
  return <Folder size={16} strokeWidth={1.5} />
}

function TeamIcon() {
  return <Users size={16} strokeWidth={1.5} />
}

// The project rail's way back to the workspace. Not a tab, so not in TAB_ICONS.
function BackIcon() {
  return <ChevronLeft size={16} strokeWidth={1.5} />
}

const TAB_ICONS: Record<Tab, () => JSX.Element> = {
  setup: TerminalIcon,
  tickets: GridIcon,
  agents: AgentIcon,
  workflows: WorkflowIcon,
  skills: SkillIcon,
  integrations: PlugIcon,
  chat: ChatIcon,
  // The same grid the rail's hand-written Streams button drew before Streams became an
  // ordinary capability — the icon is what people already recognise the area by.
  streams: GridIcon,
  models: ModelsIcon,
  runner: BoxesIcon,
  team: TeamIcon,
  settings: SettingsIcon,
  projects: ProjectsIcon,
}

export { BackIcon, AgentIcon, ChatIcon, GridIcon, ModelsIcon, PlugIcon, RunnerIcon, SettingsIcon, SkillIcon, TAB_ICONS, TerminalIcon, WorkflowIcon }
