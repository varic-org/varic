import { useCallback, useEffect, useRef, useState } from 'react'
import { Box, Flex, Text, Button, Link, DiffPane, Skeleton } from '@varic/ui'
import { FileDiff, Maximize2, Minimize2, RefreshCw, X } from '@varic/ui/icons'
import { IconButton } from '../../design-system/components/IconButton'
import { devtoolsService } from '../../services/devtoolsService'
import type { ChangedFile, FilePatch, Stream, StreamChanges } from '../../services/devtoolsService'

interface Props {
  projectId: number
  stream: Stream
  /** Local mode never pushed the branch, so a github.com/compare URL would 404 (R120). */
  isLocal: boolean
  maximized: boolean
  /** Bumped when a run finishes or the board is refreshed: read the diff again, quietly. */
  refreshKey?: number
  onToggleMaximize: () => void
  onClose?: () => void
}

// A file's own patch, fetched lazily. `stale` marks the 409 case: a run landed between the
// summary and this fetch, so the patch we would have shown belongs to a file list the user
// never saw. We say so instead of quietly mixing two snapshots (R120).
interface PatchState {
  patch?: FilePatch
  loading: boolean
  error?: string
  stale?: boolean
}

const RAIL_W = '260px'
const DIFF_MIN_W = '340px'

function splitPath(path: string): [string, string] {
  const i = path.lastIndexOf('/')
  return i === -1 ? ['', path] : [path.slice(0, i + 1), path.slice(i + 1)]
}

function FilePathLabel({ path, bold = true }: { path: string; bold?: boolean }) {
  const [dir, base] = splitPath(path)
  // The dirname truncates first and the basename never does — end-ellipsis on a full path
  // amputates the part that identifies the file.
  return (
    <Flex minW="0" flex="1" fontFamily="mono" fontSize="11px" whiteSpace="nowrap" overflow="hidden" title={path}>
      <Text as="span" color="fg.muted" overflow="hidden" textOverflow="ellipsis">{dir}</Text>
      <Text as="span" color="fg.default" fontWeight={bold ? 600 : 400} flexShrink={0}>{base}</Text>
    </Flex>
  )
}

function Counts({ file, size = '11px' }: { file: ChangedFile; size?: string }) {
  return (
    <Flex gap="6px" flexShrink={0} fontFamily="mono" fontSize={size} fontWeight={600}
      aria-label={`${file.additions} lines added, ${file.deletions} lines removed`}>
      <Text as="span" color="success.solid">+{file.additions}</Text>
      <Text as="span" color="danger.solid">&minus;{file.deletions}</Text>
    </Flex>
  )
}

// The big-surface empty/error idiom: icon, heading, one plain sentence, then the way forward.
function CenteredState({ heading, body, action }: { heading: string; body: string; action?: React.ReactNode }) {
  return (
    <Flex flex="1" direction="column" align="center" justify="center" gap="10px" textAlign="center" px="18px" py="28px">
      <FileDiff size={17} color="var(--chakra-colors-fg-muted)" />
      <Text fontSize="14px" fontWeight={650} color="fg.default">{heading}</Text>
      <Text fontSize="12px" color="fg.muted" maxW="320px" lineHeight="1.5">{body}</Text>
      {action}
    </Flex>
  )
}

/**
 * The in-app diff (R120-R122). Stream-scoped by construction: one branch and one reused PR
 * per stream, so every chat in the stream contributes to the same diff. Preview, sitting in
 * the same slot, is deliberately the opposite (per chat) — do not key this off a conversation.
 *
 * Summary first, patches on demand: the rail shows every touched file, and only the selected
 * file's patch is fetched. Maximizing never remounts this component, so the selected file and
 * both scroll positions survive it for free (R121).
 */
export function ChangesPanel({ projectId, stream, isLocal, maximized, refreshKey = 0, onToggleMaximize, onClose }: Props) {
  const [changes, setChanges] = useState<StreamChanges | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadError, setLoadError] = useState('')
  const [selected, setSelected] = useState<string>('')
  const [patches, setPatches] = useState<Record<string, PatchState>>({})
  const reqRef = useRef(0)

  const shown = useRef<StreamChanges | null>(null)

  // `quiet` is the refresh nobody pressed: no skeleton, the selected file stays selected,
  // and an answer identical to what is on screen changes nothing at all.
  const load = useCallback((quiet = false) => {
    const req = ++reqRef.current
    if (!quiet) { setLoading(true); setLoadError('') }
    devtoolsService.getStreamChanges(stream.id, projectId)
      .then(data => {
        if (reqRef.current !== req) return
        if (quiet && JSON.stringify(data) === JSON.stringify(shown.current)) return
        shown.current = data
        setChanges(data)
        setPatches({})
        // Land on the first file that can actually render a patch, so the pane opens with
        // evidence on screen rather than a rail and an empty half.
        const first = data.files.find(f => f.patch_available)?.path ?? data.files[0]?.path ?? ''
        setSelected(sel => (quiet && data.files.some(f => f.path === sel) ? sel : first))
        setLoadError('')
        setLoading(false)
      })
      .catch(err => {
        if (reqRef.current !== req || quiet) return
        setLoadError(err?.response?.data?.detail || err?.message || 'Something went wrong loading the changes.')
        setLoading(false)
      })
  }, [stream.id, projectId])

  useEffect(() => { load() }, [load])
  const seenKey = useRef(refreshKey)
  useEffect(() => {
    if (seenKey.current === refreshKey) return
    seenKey.current = refreshKey
    load(true)
  }, [refreshKey, load])

  const headSha = changes?.head_sha ?? ''
  useEffect(() => {
    if (!selected || !headSha) return
    const file = changes?.files.find(f => f.path === selected)
    if (!file || !file.patch_available) return
    if (patches[selected]?.patch || patches[selected]?.loading) return
    setPatches(p => ({ ...p, [selected]: { loading: true } }))
    devtoolsService.getStreamFilePatch(stream.id, projectId, selected, headSha)
      .then(patch => setPatches(p => ({ ...p, [selected]: { loading: false, patch } })))
      .catch(err => setPatches(p => ({
        ...p,
        [selected]: {
          loading: false,
          stale: err?.response?.status === 409,
          error: err?.response?.data?.detail || 'This file&rsquo;s changes could not be loaded.',
        },
      })))
  }, [selected, headSha, changes, patches, stream.id, projectId])

  const files = changes?.files ?? []
  const total = Math.max(changes?.files_total ?? 0, files.length)
  const selectedFile = files.find(f => f.path === selected)
  const patchState = patches[selected]

  const bar = (
    <Flex align="center" gap="8px" h="32px" px="10px" flexShrink={0}
      borderBottom="1px solid" borderColor="border.subtle">
      <Box w="7px" h="7px" borderRadius="50%" bg="accent.solid" flexShrink={0} />
      <Text fontSize="12px" fontWeight={700} color="fg.default" flexShrink={0}>Changes</Text>
      {changes && (
        <Text fontFamily="mono" fontSize="10.5px" color="fg.muted" whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis">
          &middot; {changes.head_ref} &rarr; {changes.base_ref}
        </Text>
      )}
      <Flex ml="auto" align="center" gap="6px" flexShrink={0}>
        <IconButton
          aria-label={maximized ? 'Exit full screen' : 'Maximize Changes'}
          title={maximized ? 'Back to split view (Esc)' : 'Fill the window with the changes'}
          onClick={onToggleMaximize}
        >
          {maximized ? <Minimize2 size={15} /> : <Maximize2 size={15} />}
        </IconButton>
        {onClose && (
          <IconButton
            aria-label="Close Changes"
            title="Close Changes"
            onClick={onClose}
          >
            <X size={15} />
          </IconButton>
        )}
      </Flex>
    </Flex>
  )

  if (loading) {
    return (
      <Flex direction="column" flex="1" minH="0" minW="0" bg="bg.surface" border="1px solid"
        borderColor="border.default" borderRadius="12px" overflow="hidden" aria-busy="true" aria-label="Loading changes">
        {bar}
        <Flex align="center" gap="8px" minH="36px" px="10px" bg="bg.subtle" borderBottom="1px solid" borderColor="border.subtle">
          <Skeleton h="14px" w="120px" />
          <Skeleton h="14px" w="64px" />
        </Flex>
        {['60%', '48%', '70%', '55%', '64%'].map((w, i) => (
          <Box key={i} px="12px" py="9px" borderBottom="1px solid" borderColor="border.subtle">
            <Skeleton h="14px" w={w} />
          </Box>
        ))}
      </Flex>
    )
  }

  const shell = (children: React.ReactNode, band?: React.ReactNode) => (
    <Flex direction="column" flex="1" minH="0" minW="0" bg="bg.surface" border="1px solid"
      borderColor="border.default" borderRadius="12px" overflow="hidden">
      {bar}
      {band}
      {children}
    </Flex>
  )

  if (loadError || !changes || changes.state === 'unavailable') {
    return shell(
      <CenteredState
        heading="The changes aren&rsquo;t available right now"
        body={loadError || changes?.detail || 'We could not read this workstream&rsquo;s diff.'}
        action={
          <Button variant="ghost" h="28px" px="14px" fontSize="13px" onClick={() => load()}>
            <RefreshCw size={13} /> Try again
          </Button>
        }
      />,
    )
  }

  if (changes.state === 'shipped') {
    return shell(
      <CenteredState
        heading="These changes are already shipped"
        body={changes.detail || `This workstream was merged into ${changes.base_ref}, so there is nothing left to compare.`}
      />,
    )
  }

  if (changes.state === 'empty' || files.length === 0) {
    return shell(
      <CenteredState
        heading="No file changes"
        body="This workstream hasn&rsquo;t changed any files yet."
      />,
    )
  }

  const band = (
    <Flex align="center" gap="8px" wrap="wrap" minH="38px" px="10px" py="5px" flexShrink={0}
      bg="bg.subtle" borderBottom="1px solid" borderColor="border.subtle">
      <Text fontSize="13px" fontWeight={700} color="fg.default">
        {total} {total === 1 ? 'file' : 'files'} changed
        {changes.files_truncated ? ` (showing the first ${files.length})` : ''}
      </Text>
      <Flex gap="8px" fontFamily="mono" fontSize="12px" fontWeight={650}
        aria-label={`${changes.additions} lines added, ${changes.deletions} lines removed`}>
        <Text as="span" color="success.solid">+{changes.additions}</Text>
        <Text as="span" color="danger.solid">&minus;{changes.deletions}</Text>
      </Flex>
      {changes.compare_url && !isLocal ? (
        <Link href={changes.compare_url} target="_blank" rel="noreferrer" ml="auto"
          fontSize="13px" fontWeight={700} color="accent.solid" whiteSpace="nowrap"
          aria-label="View the full diff on GitHub, opens in a new tab">
          View on GitHub &#8599;
        </Link>
      ) : (
        // R120: local streams usually never push, so there is no compare URL to offer. Name
        // the branch instead of dangling a link that would 404.
        <Text ml="auto" fontFamily="mono" fontSize="10.5px" color="fg.muted" whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis" maxW="180px">
          {changes.head_ref}
        </Text>
      )}
    </Flex>
  )

  return shell(
    // Docked, the pane is ~400px: a file rail BESIDE the code left the code ~140px, which
    // wrapped it a few characters per line. So the files sit ABOVE the code there, and the
    // code gets the pane's whole width; side by side returns when maximised.
    <Flex flex="1" minH="0" direction={maximized ? 'row' : 'column'}>
      <Box flexShrink={0} overflowY="auto" role="tablist" aria-label="Changed files"
        {...(maximized
          ? { flexBasis: RAIL_W, borderRight: '1px solid' }
          : { maxH: '132px', borderBottom: '1px solid' })}
        borderColor="border.subtle">
        {files.map(f => (
          <Flex as="button" key={f.path} role="tab"
            aria-selected={f.path === selected}
            onClick={() => setSelected(f.path)}
            align="center" gap="7px" w="100%" minH="32px" px="10px" py="7px" textAlign="left"
            borderTop="1px solid" borderColor="border.subtle"
            borderLeft="2px solid" borderLeftColor={f.path === selected ? 'accent.solid' : 'transparent'}
            bg={f.path === selected ? 'bg.hover' : 'transparent'}
            _hover={{ bg: 'bg.hover' }} cursor="pointer">
            <FilePathLabel path={f.path} />
            {f.binary
              ? <Text fontSize="12px" color="fg.muted" flexShrink={0}>binary</Text>
              : <Counts file={f} />}
          </Flex>
        ))}
      </Box>

      <Flex flex="1" minW="0" minH="0" direction="column" overflow="auto">
        {selectedFile && (
          <Flex position="sticky" top="0" left="0" zIndex={1} align="center" gap="8px" px="14px" py="8px"
            flexShrink={0} bg="bg.surface" borderBottom="1px solid" borderColor="border.subtle">
            <FilePathLabel path={selectedFile.path} />
            {selectedFile.status === 'renamed' && selectedFile.old_path && (
              <Text fontSize="12px" color="fg.muted" flexShrink={0}>
                renamed from <Text as="span" fontFamily="mono">{selectedFile.old_path}</Text>
              </Text>
            )}
            {!selectedFile.binary && <Counts file={selectedFile} size="12px" />}
          </Flex>
        )}

        {selectedFile?.binary ? (
          <CenteredState heading="Binary file" body="Images and other binary files have no text diff." />
        ) : patchState?.loading ? (
          <Box px="14px" py="12px">
            {['70%', '55%', '80%', '48%', '66%'].map((w, i) => (
              <Skeleton key={i} h="12px" w={w} mb="8px" />
            ))}
          </Box>
        ) : patchState?.stale ? (
          <CenteredState
            heading="These changes moved on"
            body="A new run landed while you were reading, so this file&rsquo;s diff no longer matches the list."
            action={
              <Button variant="ghost" h="28px" px="14px" fontSize="13px" onClick={() => load()}>
                <RefreshCw size={13} /> Reload the changes
              </Button>
            }
          />
        ) : patchState?.error ? (
          <CenteredState heading="This file couldn&rsquo;t be loaded" body={patchState.error} />
        ) : patchState?.patch ? (
          // Never narrower than a readable line: below this the code area scrolls sideways
          // (inside itself; the file header above is sticky) instead of wrapping per character.
          <Box minW={DIFF_MIN_W}>
            {/* SPLIT only when there is room for two columns. The pane lives in the
                420px chat rail, and a side-by-side table sized to its content puts the
                entire "after" column off-screen there — it gets cut off on the right, so
                you scroll to reach any of the new code, which is the half you actually
                came to read. Unified has one column, so it cannot have
                an off-screen half at any width; maximised, split earns its space back. */}
            <DiffPane
              patch={patchState.patch.patch}
              viewType={maximized ? 'split' : 'unified'}
              // WRAP, never scroll sideways. DiffPane defaults to wrapLines=false,
              // which sizes the table to `max-content` — so a long line pushed the
              // whole right-hand column past the window and reading a diff meant
              // scrolling horizontally to chase every line. In a review surface that is
              // the wrong trade: you are scanning for what changed, and a line you have
              // to go and fetch is a line you skip. Wrapping keeps every character on
              // screen at any pane width, so it should never happen.
              wrapLines
            />
            {patchState.patch.truncated && (
              // R122: a clipped patch always says it was clipped.
              <Text px="14px" py="6px" bg="bg.subtle" fontSize="12px" color="fg.muted" textAlign="center">
                This file is too large to show in full &mdash; the rest is on the branch.
              </Text>
            )}
          </Box>
        ) : selectedFile && !selectedFile.patch_available ? (
          <CenteredState
            heading="No diff for this file"
            body="It is too large to render here, so only its file-level summary is shown."
          />
        ) : null}
      </Flex>
    </Flex>,
    band,
  )
}
