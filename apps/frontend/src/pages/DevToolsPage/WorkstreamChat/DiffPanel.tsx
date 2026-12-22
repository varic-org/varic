import { useEffect, useState } from 'react'
import { Box, DiffPane, Flex, Skeleton, Text } from '@varic/ui'
import { Maximize2, Minimize2, X } from '@varic/ui/icons'
import { IconButton } from '../../../design-system/components/IconButton'
import type { CheckpointFile } from '../../../services/agentsLocalTypes'
import { extractError } from '../../../utils/apiError'
import { Counts } from './StepCard'
import { filesLabel } from './steps'

/** A set of changes to show: one step's, or all of the workstream's. */
export interface DiffSource {
  /** Names the commits compared: a file's patch is read once per key. */
  key: string
  /** Said before the file count; none for a single step. */
  label?: string
  files: CheckpointFile[]
  additions?: number
  deletions?: number
  reverted?: boolean
  /** Why there are no files to show yet: still loading, or the read failed. */
  loading?: boolean
  error?: string
  patch: (path: string) => Promise<{ patch?: string }>
}

interface DiffPanelProps {
  source: DiffSource
  /** '' = the first file with a text diff. */
  selected: string
  onSelect: (path: string) => void
  maximized: boolean
  /** Its width beside the chat, in pixels. */
  width: number
  onToggleMaximize: () => void
  onClose: () => void
}

function Note({ children }: { children: string }) {
  return <Text px="14px" py="20px" fontSize="13px" color="fg.muted" textAlign="center">{children}</Text>
}

/** A diff: its files, and the picked file's patch, read when it is picked. */
export function DiffPanel({ source, selected: asked, onSelect, maximized, width, onToggleMaximize, onClose }: DiffPanelProps) {
  const { files } = source
  const selected = asked || (files.find(f => !f.binary) ?? files[0])?.path || ''
  const file = files.find(f => f.path === selected)
  const key = `${source.key}:${selected}`
  const [patches, setPatches] = useState<Record<string, { patch?: string; error?: string }>>({})
  const wanted = !!file && !file.binary && !file.cut
  useEffect(() => {
    if (!wanted || patches[key]) return
    let live = true
    source.patch(selected)
      .then(r => { if (live) setPatches(p => ({ ...p, [key]: { patch: r.patch ?? '' } })) })
      .catch(e => { if (live) setPatches(p => ({ ...p, [key]: { error: extractError(e, 'This file’s changes could not be loaded.') } })) })
    return () => { live = false }
  }, [key, wanted])
  const got = patches[key]
  return <Flex direction="column" minH="0" minW="0" bg="bg.surface"
    {...(maximized ? { flex: '1' } : { flexShrink: 0, style: { flexBasis: width } })} aria-label={source.label ? 'All changes in this workstream' : 'Changes in this step'} role="region">
    <Flex align="center" gap="8px" h="36px" px="10px" flexShrink={0} borderBottomWidth="1px" borderColor="border.subtle">
      <Text fontSize="12px" fontWeight={700} truncate>{source.label ? `${source.label} · ` : ''}{filesLabel(files.length)}</Text>
      <Counts additions={source.additions} deletions={source.deletions} />
      {source.reverted && <Text fontSize="12px" color="fg.muted">Reverted</Text>}
      <Flex ml="auto" align="center" gap="6px" flexShrink={0}>
        <IconButton aria-label={maximized ? 'Back to split view' : 'Maximize the diff'} title={maximized ? 'Back to split view' : 'Fill the window with the diff'}
          onClick={onToggleMaximize}>{maximized ? <Minimize2 size={15} /> : <Maximize2 size={15} />}</IconButton>
        <IconButton aria-label="Close the diff" title="Close the diff" onClick={onClose}><X size={15} /></IconButton>
      </Flex>
    </Flex>
    <Flex flex="1" minH="0" direction={maximized ? 'row' : 'column'}>
      <Box flexShrink={0} overflowY="auto" role="tablist" aria-label="Changed files" borderColor="border.subtle"
        {...(maximized ? { flexBasis: '260px', borderRightWidth: '1px' } : { maxH: '132px', borderBottomWidth: '1px' })}>
        {files.map(f => <Flex as="button" key={f.path} role="tab" aria-selected={f.path === selected} onClick={() => onSelect(f.path)}
          align="center" gap="8px" w="100%" minH="30px" px="10px" py="6px" textAlign="left" cursor="pointer"
          borderLeftWidth="2px" borderLeftColor={f.path === selected ? 'accent.solid' : 'transparent'}
          bg={f.path === selected ? 'bg.hover' : 'transparent'} _hover={{ bg: 'bg.hover' }}>
          <Text flex="1" minW="0" truncate fontFamily="mono" fontSize="11.5px" title={f.path}>{f.path}</Text>
          {f.binary ? <Text fontSize="12px" color="fg.muted" flexShrink={0}>binary</Text> : <Counts additions={f.additions} deletions={f.deletions} />}
        </Flex>)}
      </Box>
      <Box flex="1" minW="0" minH="0" overflow="auto">
        {source.error ? <Text role="alert" px="14px" py="20px" fontSize="13px" color="danger.solid">{source.error}</Text>
          : source.loading ? <Note>Loading the changes…</Note>
          : !files.length ? <Note>Nothing differs from where this workstream started.</Note>
          : !file ? <Note>Pick a file to see what changed.</Note>
          : file.binary ? <Note>This is a binary file, so there is no text diff.</Note>
          : file.cut ? <Note>Too large to show here.</Note>
            : got?.error ? <Text role="alert" px="14px" py="20px" fontSize="13px" color="danger.solid">{got.error}</Text>
              : got?.patch === undefined ? <Box px="14px" py="12px" aria-busy="true" aria-label="Loading the diff">
                {['70%', '55%', '80%', '48%'].map(w => <Skeleton key={w} h="12px" w={w} mb="8px" />)}</Box>
                : <DiffPane patch={got.patch} viewType={maximized ? 'split' : 'unified'} minW="340px" />}
      </Box>
    </Flex>
  </Flex>
}
