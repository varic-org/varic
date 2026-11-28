import { useState } from 'react'
import { Box, Button, Grid, Text } from '@varic/ui'
import { Check, ChevronDown, ChevronRight, X } from '@varic/ui/icons'
import type { AgentStep } from '../../../services/agentsLocalTypes'
import { elapsed, payloadText } from './turnPresentation'
import { Spinner } from './threadParts'

interface StepRowProps { step: AgentStep; result?: AgentStep; next?: AgentStep; working: boolean }
const LABELS: Record<string, string> = { bash: 'run', powershell: 'run', shell: 'run', command_execution: 'run', grep: 'search',
  web_search: 'search', read: 'read', write: 'edit', edit: 'edit', file_change: 'edit', find: 'list', ls: 'list' }
const SHELL = /^"?[^"\s]*(powershell|pwsh|cmd|bash|sh)(\.exe)?"?\s+(-Command|-c|\/c)\s+/i

function summarize(args: unknown): string {
  if (!args || typeof args !== 'object') return String(args ?? '')
  const a = args as { command?: unknown; changes?: { path?: string; kind?: string }[]; path?: string; pattern?: string }
  if (typeof a.command === 'string') return a.command.replace(SHELL, '').replace(/^(["'])(.*)\1$/s, '$2')
  if (Array.isArray(a.changes)) return a.changes.map(c => `${c.path?.split(/[\\/]/).pop() ?? 'file'}${c.kind ? ` (${c.kind})` : ''}`).join(', ')
  if (a.path || a.pattern) return [a.pattern && `"${a.pattern}"`, a.path].filter(Boolean).join(' in ')
  return Object.values(a).map(v => typeof v === 'string' ? v : JSON.stringify(v)).join(' · ')
}
const CODE = { as: 'pre', m: 0, p: '10px 12px', bg: 'bg.hover', borderWidth: '1px', borderColor: 'border.default', borderRadius: '8px',
  fontFamily: 'mono', fontSize: '12px', lineHeight: 1.55, whiteSpace: 'pre-wrap', overflowWrap: 'anywhere', maxH: '320px', overflowY: 'auto' } as const
const SECTION = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.subtle' } as const

function Given({ step }: { step: AgentStep }) {
  const [open, setOpen] = useState(false)
  const p = step.payload as { instructions?: string; message?: string; resumed?: boolean; harness?: string }
  // codex keeps a chat's instructions from its start; claude and pi are sent them every turn
  const kept = p.resumed && p.harness === 'codex'
  return <Box px="8px" py="4px">
    <Button variant="ghost" size="sm" h="auto" p="0" gap="4px" fontSize="13px" fontWeight="normal" color="fg.muted" onClick={() => setOpen(!open)}>
      {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}What it was given</Button>
    {open && <Grid gap="8px" mt="6px">
      <Text {...SECTION}>Instructions{kept ? ' · kept from the start of this chat' : ''}</Text><Box {...CODE}>{p.instructions || '(none)'}</Box>
      <Text {...SECTION}>Message</Text><Box {...CODE}>{p.message || '(none)'}</Box>
    </Grid>}
  </Box>
}

const lines = (text: string) => { const n = text.split('\n').length; return `${n} line${n === 1 ? '' : 's'}` }

export function StepRow({ step, result, next, working }: StepRowProps) {
  const [expanded, setExpanded] = useState(false)
  if (step.kind === 'approval' || step.kind === 'approval_result') {
    const p = step.payload as { text?: string; decision?: string; always?: boolean }
    const line = step.kind === 'approval' ? `Asked before running: ${p.text}`
      : `${p.decision === 'allow' ? 'Allowed' : 'Denied'}${p.always ? ' · saved as a rule' : ''}`
    return <Text px="8px" py="4px" fontSize="13px" color="fg.muted" whiteSpace="pre-wrap" overflowWrap="anywhere">{line}</Text>
  }
  if (step.kind === 'context') return <Given step={step} />
  if (step.kind === 'thinking') return <Box px="8px" py="4px">
    <Button variant="ghost" size="sm" h="auto" p="0" gap="4px" fontSize="13px" fontWeight="normal" color="fg.muted"
      aria-expanded={expanded} onClick={() => setExpanded(v => !v)}>
      {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} />}Thinking</Button>
    {expanded && <Text mt="6px" pl="17px" fontSize="13px" color="fg.muted" whiteSpace="pre-wrap" overflowWrap="anywhere">
      {payloadText(step.payload)}</Text>}
  </Box>
  if (step.kind === 'model_text' || step.kind === 'status') return <Text px="8px" py="4px" fontSize="13px" color="fg.muted"
    whiteSpace="pre-wrap" overflowWrap="anywhere">{payloadText(step.payload)}</Text>
  const payload = step.payload as { args?: unknown; arguments?: unknown; error?: boolean } | null
  const args = payload?.args ?? payload?.arguments ?? (step.kind === 'error' ? undefined : step.payload)
  const pending = working && step.kind === 'tool_call' && !result
  const failed = step.kind === 'error' || result?.kind === 'error' || !!(result?.payload as { error?: boolean } | null)?.error
  const output = result ? payloadText(result.payload) : step.kind === 'tool_result' || step.kind === 'error' ? payloadText(step.payload) : ''
  const summary = step.kind === 'error' ? output.split('\n')[0]
    : summarize(args)
  const took = elapsed(step.created_at, next?.created_at ?? result?.created_at ?? (working ? null : step.created_at))
  const meta = pending ? `running · ${took}` : failed ? took : [output && lines(output), took].filter(Boolean).join(' · ')
  return <Box>
    <Button variant="ghost" onClick={() => setExpanded(v => !v)} aria-expanded={expanded} display="grid" w="100%" h="auto" minH="28px"
      gridTemplateColumns="14px 16px 58px minmax(0, 1fr) auto" alignItems="center" gap="8px" px="8px" py="0" borderRadius="6px"
      textAlign="left" fontFamily="mono" fontSize="12.5px" fontWeight="normal" color={failed ? 'danger.solid' : 'fg.default'}
      bg={failed ? 'danger.subtle' : expanded || pending ? 'bg.subtle' : undefined} _hover={{ bg: failed ? 'danger.subtle' : 'bg.subtle' }}>
      {expanded ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
      <Box color={failed ? 'danger.solid' : 'accent.solid'}>{failed ? <X size={14} /> : pending ? <Spinner /> : <Check size={14} />}</Box>
      <Text fontWeight={500} truncate>{step.kind === 'error' ? 'error' : LABELS[step.name.toLowerCase()] ?? step.name ?? 'tool'}</Text>
      <Text truncate color={failed ? 'danger.solid' : 'fg.muted'}>{summary}</Text>
      <Text fontSize="11.5px" color={failed ? 'danger.solid' : 'fg.subtle'}>{meta}</Text>
    </Button>
    {expanded && <Grid gap="8px" m="6px 0 8px 30px">
      {args !== undefined && <><Text {...SECTION}>Arguments</Text><Box {...CODE}>{JSON.stringify(args, null, 2)}</Box></>}
      {step.kind !== 'error' && <Text fontSize="12px" fontWeight={600} color="fg.muted" mt="4px">
        Result{output ? ` · ${lines(output)}` : ''}</Text>}
      <Box {...CODE}>{output || (pending ? 'Running…' : (result || step.kind === 'tool_result') && !failed ? '(no output)' : 'No result recorded.')}</Box>
    </Grid>}
  </Box>
}
