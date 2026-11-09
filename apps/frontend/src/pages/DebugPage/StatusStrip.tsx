import { Flex, Box, Text } from '@varic/ui'

// Single source of truth for the "(exit N)" suffix, shared by the footer (via
// re-export from index) + the chips below. Suppresses null and 0 with an explicit
// check so truthiness vs null handling can't drift between the two call sites.
export function exitSuffix(exitCode?: number | null): string {
  return exitCode != null && exitCode !== 0 ? ` (exit ${exitCode})` : ''
}

function isFailExit(exitCode?: number | null): boolean {
  return exitCode != null && exitCode !== 0
}

// status → dot color (semantic tokens). A non-zero exit is rendered danger
// regardless of the label.
function dotColor(status: string, exitCode?: number | null): string {
  if (isFailExit(exitCode)) return 'danger.solid'
  switch (status) {
    case 'up':
    case 'running':
      return 'success.solid'
    case 'starting':
    case 'restarting':
      return 'warning.solid'
    case 'exited':
      return 'danger.solid'
    default:
      return 'fg.muted'
  }
}

export interface Chip {
  key: string
  label: string
  status: string
  exitCode?: number | null
}

// Map a raw source key ('backend' | 'runner:<projectId>' | other) to a friendly
// label. A runner is shown by its PROJECT NAME (e.g. "runner · todo") instead of the
// opaque numeric id, falling back to the raw "runner:<id>" until names are known.
export function runnerLabel(source: string, names?: Record<string, string>): string {
  if (source === 'llm') return 'LLM' // the model-exchange transparency log (R34)
  if (source.startsWith('runner:')) {
    const name = names?.[source.slice('runner:'.length)]
    return name ? `runner · ${name}` : source
  }
  return source
}

export function chipsFromSnapshot(snap?: StatusSnapshot | null, names?: Record<string, string>): Chip[] {
  if (!snap) return []
  const out: Chip[] = [
    // The snapshot's key for the backend server is still `orchestrator` (apps/desktop supervisor).
    { key: 'backend', label: 'backend', status: snap.orchestrator?.status ?? 'down', exitCode: snap.orchestrator?.exitCode },
  ]
  for (const id of Object.keys(snap.runners ?? {})) {
    const r = snap.runners[id]
    out.push({ key: `runner:${id}`, label: runnerLabel(`runner:${id}`, names), status: r?.status ?? 'down', exitCode: r?.exitCode })
  }
  return out
}

function ChipView({ chip }: { chip: Chip }) {
  const showExit = isFailExit(chip.exitCode)
  const aria = `${chip.label} ${chip.status}${showExit ? `, exit ${chip.exitCode}` : ''}`
  return (
    <Flex align="center" gap="6px" aria-label={aria}>
      <Box w="8px" h="8px" borderRadius="full" bg={dotColor(chip.status, chip.exitCode)} flexShrink={0} />
      <Text textStyle="caption" color="fg.default">{chip.label}</Text>
      <Text textStyle="caption" color="fg.muted">{chip.status}</Text>
      {showExit && (
        <Text textStyle="caption" color="danger.solid">(exit {chip.exitCode})</Text>
      )}
    </Flex>
  )
}

export function StatusStrip({ chips }: { chips: Chip[] }) {
  if (!chips.length) {
    return (
      <Flex px="20px" py="8px" bg="bg.surface" borderBottom="1px solid" borderColor="border.default">
        <Text textStyle="caption" color="fg.muted">Services stopped.</Text>
      </Flex>
    )
  }
  return (
    <Flex px="20px" py="8px" gap="16px" wrap="wrap" bg="bg.surface" borderBottom="1px solid" borderColor="border.default">
      {chips.map((c) => <ChipView key={c.key} chip={c} />)}
    </Flex>
  )
}
