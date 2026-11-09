import { useState, useEffect, useCallback } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import { MarkdownLink } from '../../design-system/components/MarkdownLink'
import { MarkdownEditor } from '../../design-system'
import { Spinner } from '../../design-system/components/Spinner'
import { Box, Flex, Text, Heading, Code, Button } from '@varic/ui'
import { devtoolsService } from '../../services'
import type { RulebookOut } from '../../services/devtoolsService'
import { extractError } from '../../utils/apiError'
import { rulebookView } from './rulebookState'

interface Props {
  projectId: number
}

const mdComponents = {
  a: MarkdownLink,
  h1: ({ children }: { children?: React.ReactNode }) => (
    <Heading as="h1" fontFamily="heading" fontSize="20px" color="fg.default" mb="8px" mt="16px">{children}</Heading>
  ),
  h2: ({ children }: { children?: React.ReactNode }) => (
    <Heading as="h2" fontFamily="heading" fontSize="17px" color="fg.default" mb="6px" mt="14px">{children}</Heading>
  ),
  h3: ({ children }: { children?: React.ReactNode }) => (
    <Heading as="h3" fontFamily="heading" fontSize="15px" color="fg.default" mb="4px" mt="12px">{children}</Heading>
  ),
  p: ({ children }: { children?: React.ReactNode }) => (
    <Text mb="8px" mt="0">{children}</Text>
  ),
  strong: ({ children }: { children?: React.ReactNode }) => (
    <Text as="strong" fontWeight={700} color="fg.default">{children}</Text>
  ),
  em: ({ children }: { children?: React.ReactNode }) => (
    <Text as="em" fontStyle="italic" color="fg.muted">{children}</Text>
  ),
  ul: ({ children }: { children?: React.ReactNode }) => (
    <Box as="ul" pl="20px" mb="8px" mt="4px">{children}</Box>
  ),
  ol: ({ children }: { children?: React.ReactNode }) => (
    <Box as="ol" pl="20px" mb="8px" mt="4px">{children}</Box>
  ),
  li: ({ children }: { children?: React.ReactNode }) => (
    <Box as="li" mb="3px">{children}</Box>
  ),
  code: ({ className, children }: { className?: string; children?: React.ReactNode }) => {
    const isBlock = Boolean(className)
    if (isBlock) {
      return (
        <Box as="pre" bg="bg.subtle" border="1px solid" borderColor="border.default" borderRadius="6px" p="10px 14px" overflowX="auto" mb="8px">
          <Code textStyle="code" fontSize="13px" color="fg.default">{children}</Code>
        </Box>
      )
    }
    return (
      <Code textStyle="code" fontSize="13px" bg="bg.subtle" border="1px solid" borderColor="border.default" borderRadius="3px" px="5px" py="1px" color="fg.default">
        {children}
      </Code>
    )
  },
  blockquote: ({ children }: { children?: React.ReactNode }) => (
    <Box as="blockquote" borderLeft="3px solid" borderColor="border.default" pl="12px" color="fg.muted" my="8px">{children}</Box>
  ),
  hr: () => (
    <Box as="hr" border="none" borderTop="1px solid" borderColor="border.default" my="12px" />
  ),
}

export default function RulebookTab({ projectId }: Props) {
  const [data, setData] = useState<RulebookOut | null>(null)
  const [loading, setLoading] = useState(true)
  const [enabled, setEnabled] = useState(false)
  const [userMdDraft, setUserMdDraft] = useState('')
  const [dirty, setDirty] = useState(false)
  const [saving, setSaving] = useState(false)
  const [rescanning, setRescanning] = useState(false)
  const [enabling, setEnabling] = useState(false)
  const [actionError, setActionError] = useState<string | null>(null)
  const [selectedTab, setSelectedTab] = useState<'system' | 'user'>('system')
  const [mode, setMode] = useState<'preview' | 'edit'>('preview')
  const [saveSuccess, setSaveSuccess] = useState(false)

  useEffect(() => {
    setLoading(true)
    Promise.all([
      devtoolsService.getRulebook(projectId),
      devtoolsService.getProject(projectId),
    ])
      .then(([rb, project]) => {
        setData(rb)
        setEnabled(project.rulebook_enabled)
        setUserMdDraft(rb.user_md)
      })
      .catch(console.error)
      .finally(() => setLoading(false))
  }, [projectId])

  // Periodic refresh — polls fast (5s) while a scan is in flight, slow (30s) otherwise.
  // Never overwrites in-progress user edits (only setData; userMdDraft is separate).
  useEffect(() => {
    let timer: ReturnType<typeof setTimeout>
    const tick = () => {
      Promise.all([
        devtoolsService.getRulebook(projectId),
        devtoolsService.getProject(projectId),
      ])
        .then(([rb, project]) => {
          setData(rb)
          setEnabled(project.rulebook_enabled)
          const scanning = rb.scan_state === 'scanning' || rb.scan_state === 'pending'
          timer = setTimeout(tick, scanning ? 5000 : 30000)
        })
        .catch(() => { timer = setTimeout(tick, 30000) })
    }
    timer = setTimeout(tick, 5000)
    return () => clearTimeout(timer)
  }, [projectId])

  const handleEnable = () => {
    setEnabling(true)
    setActionError(null)
    devtoolsService.setRulebookEnabled(projectId, true)
      .then(project => setEnabled(project.rulebook_enabled))
      .catch(err => setActionError(extractError(err)))
      .finally(() => setEnabling(false))
  }

  const handleRescan = () => {
    setRescanning(true)
    setActionError(null)
    devtoolsService.rescanRulebook(projectId)
      .then(d => setData(d))
      .catch(err => setActionError(extractError(err)))
      .finally(() => setRescanning(false))
  }

  // `pending` is NOT `scanning`: a queued scan that no worker can claim has nothing in
  // flight, so it gets no spinner and — once the server marks it stale — the button back.
  const view = rulebookView(data, rescanning)

  const handleSaveUserMd = useCallback(() => {
    setSaving(true)
    setActionError(null)
    devtoolsService.updateUserRulebook(projectId, userMdDraft)
      .then(d => { setData(d); setDirty(false); setMode('preview'); setSaveSuccess(true); setTimeout(() => setSaveSuccess(false), 3000) })
      .catch(err => setActionError(extractError(err)))
      .finally(() => setSaving(false))
  }, [projectId, userMdDraft])

  const handleUserMdChange = (v: string | undefined) => {
    setUserMdDraft(v ?? '')
    setDirty(true)
  }

  return (
    <Box flex="1" overflowY="auto" px="28px" py="20px">
      <Heading level={2} mb="20px">
        Codebase Rulebook
      </Heading>

      {loading ? (
        <Flex align="center" gap="8px">
          <Spinner />
          <Text textStyle="bodySmall" color="fg.muted">Loading…</Text>
        </Flex>
      ) : !data ? (
        <Text textStyle="bodySmall" color="danger.solid">
          Couldn't load the rulebook. Refresh to try again.
        </Text>
      ) : !enabled ? (
        <Box maxW="640px" border="1px solid" borderColor="border.default" borderRadius="8px" p="18px 20px" bg="bg.subtle">
          <Text textStyle="body" fontWeight={600} color="fg.default" mb="6px">
            Rulebook generation is off for this project
          </Text>
          <Text textStyle="bodySmall" color="fg.muted" lineHeight="1.6" mb="14px">
            Turn it on to learn this repo's conventions and inject them into every run, so PRs match how your codebase is written.
          </Text>
          {actionError && (
            <Text textStyle="caption" fontSize="12px" color="danger.solid" mb="10px">{actionError}</Text>
          )}
          <Button
            variant="solid"
            onClick={handleEnable}
            disabled={enabling}
          >
            {enabling ? 'Enabling…' : 'Enable rulebook generation'}
          </Button>
        </Box>
      ) : (
        <Box maxW="1000px" display="flex" flexDirection="column" gap="16px">
          {actionError && (
            <Text textStyle="caption" fontSize="12px" color="danger.solid">{actionError}</Text>
          )}

          {/* Tab header */}
          <Flex gap="0" borderBottom="1px solid" borderColor="border.default">
            <Button
              variant="ghost"
              onClick={() => setSelectedTab('system')}
              fontWeight={selectedTab === 'system' ? 700 : 500}
              px="20px"
              py="12px"
              height="auto"
              borderRadius="0"
              borderBottom={selectedTab === 'system' ? '2px solid' : '2px solid transparent'}
              borderBottomColor={selectedTab === 'system' ? 'accent.solid' : undefined}
              color={selectedTab === 'system' ? 'accent.solid' : 'fg.muted'}
            >
              System
            </Button>
            <Button
              variant="ghost"
              onClick={() => setSelectedTab('user')}
              fontWeight={selectedTab === 'user' ? 700 : 500}
              px="20px"
              py="12px"
              height="auto"
              borderRadius="0"
              borderBottom={selectedTab === 'user' ? '2px solid' : '2px solid transparent'}
              borderBottomColor={selectedTab === 'user' ? 'accent.solid' : undefined}
              color={selectedTab === 'user' ? 'accent.solid' : 'fg.muted'}
            >
              User
            </Button>
          </Flex>

          {/* System tab */}
          {selectedTab === 'system' && (
            <Box>
              <Flex align="center" gap="10px" mb="16px">
                <Text textStyle="bodySmall" fontWeight={600} color="fg.default">
                  Auto-generated rules
                </Text>
                <Box flex="1" />
                {(view.chip || view.showSpinner) && (
                  <Flex align="center" gap="6px" role="status">
                    {view.showSpinner && <Spinner size={12} aria-label="Scanning" />}
                    <Text
                      textStyle="caption"
                      fontSize="12px"
                      fontWeight={500}
                      color={view.chipTone === 'accent' ? 'accent.solid' : 'fg.muted'}
                    >
                      {view.chip}
                    </Text>
                  </Flex>
                )}
                <Button
                  variant="outline"
                  size="sm"
                  onClick={handleRescan}
                  disabled={!view.canRescan}
                >
                  {view.showSpinner ? 'Rescanning…' : 'Generate again'}
                </Button>
              </Flex>
              {data.scan_state === 'failed' && (
                <Box
                  mb="16px"
                  p="10px 14px"
                  borderRadius="6px"
                  bg="danger.subtle"
                  border="1px solid"
                  borderColor="danger.solid"
                >
                  <Text textStyle="bodySmall" fontWeight={700} color="danger.solid" mb="2px">
                    Last scan failed
                  </Text>
                  <Text textStyle="bodySmall" color="fg.default">
                    {data.scan_error || "The rulebook scan didn't finish. Try Generate again."}
                  </Text>
                </Box>
              )}
              {data.system_md ? (
                <Box
                  border="1px solid"
                  borderColor="border.default"
                  borderRadius="6px"
                  p="16px"
                  textStyle="body"
                  lineHeight="1.7"
                  color="fg.default"
                  bg="bg.canvas"
                >
                  <ReactMarkdown remarkPlugins={[remarkGfm]} components={mdComponents}>
                    {data.system_md}
                  </ReactMarkdown>
                </Box>
              ) : (
                <Text textStyle="bodySmall" color="fg.muted">
                  {view.body}
                </Text>
              )}
            </Box>
          )}

          {/* User tab */}
          {selectedTab === 'user' && (
            <Box>
              <Flex align="center" justify="space-between" gap="10px" mb="12px">
                <Box>
                  <Text textStyle="bodySmall" fontWeight={600} color="fg.default" mb="4px">
                    Your customizations
                  </Text>
                  <Text textStyle="caption" fontSize="12px" color="fg.muted" lineHeight="1.5">
                    Add your own rules or override auto-generated ones. Written in Markdown.
                  </Text>
                </Box>
                {saveSuccess && (
                  <Text textStyle="bodySmall" color="success.solid" whiteSpace="nowrap">
                    Saved
                  </Text>
                )}
                {dirty && (
                  <Text textStyle="bodySmall" color="accent.solid" whiteSpace="nowrap">
                    unsaved changes
                  </Text>
                )}
              </Flex>
              <Box mb="12px">
                <MarkdownEditor
                  value={userMdDraft}
                  onChange={handleUserMdChange}
                  height={400}
                  preview={mode}
                />
              </Box>
              <Flex gap="8px">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setMode(mode === 'edit' ? 'preview' : 'edit')}
                  disabled={saving}
                >
                  {mode === 'edit' ? 'Preview' : 'Edit'}
                </Button>
                {dirty && (
                  <>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => { setUserMdDraft(data.user_md); setDirty(false) }}
                      disabled={saving}
                    >
                      Discard
                    </Button>
                    <Button
                      variant="solid"
                      size="sm"
                      onClick={handleSaveUserMd}
                      disabled={saving}
                    >
                      {saving ? 'Saving…' : 'Save'}
                    </Button>
                  </>
                )}
              </Flex>
            </Box>
          )}
        </Box>
      )}
    </Box>
  )
}
