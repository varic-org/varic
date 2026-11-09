import { useState } from 'react'
import { Box, Button, Flex, Input, Text, Textarea } from '@varic/ui'
import { Copy, RotateCw } from '@varic/ui/icons'

const LABEL = { fontSize: '11px', fontWeight: 600, letterSpacing: '0.07em', textTransform: 'uppercase', color: 'fg.subtle' } as const
export const SAMPLE = '{\n  "action": "opened",\n  "issue": { "title": "Saving a todo fails", "user": "maya" }\n}'

export const webhookReach = (cloud: boolean) => cloud
  ? 'It is public: GitHub and other services can call it directly, and it runs on the project’s worker.'
  : 'It answers on this computer; for GitHub and other services, point a tunnel (such as cloudflared) at its port.'

export function renderPrompt(template: string, payload: unknown): string {
  const whole = typeof payload === 'string' ? payload : JSON.stringify(payload, null, 2)
  if (!template.trim()) return `A webhook arrived. Its body:\n\n${whole}`
  return template.replace(/{{\s*([\w.-]+)\s*}}/g, (_, path: string) => {
    if (path === 'body') return whole
    let value: unknown = payload
    for (const key of path.split('.')) value = value && typeof value === 'object' ? (value as Record<string, unknown>)[key] : undefined
    return value === undefined || value === null ? '' : typeof value === 'string' ? value : JSON.stringify(value)
  })
}

interface WebhookFieldsProps {
  prompt: string
  onPrompt: (prompt: string) => void
  sample: string
  onSample: (sample: string) => void
  url: string
  onNewUrl?: () => void
  cloud?: boolean
}

export function WebhookFields({ prompt, onPrompt, sample, onSample, url, onNewUrl, cloud }: WebhookFieldsProps) {
  const [copied, setCopied] = useState(false)
  let payload: unknown = sample
  try { payload = JSON.parse(sample) } catch { }
  const copy = () => void navigator.clipboard?.writeText(url).then(() => setCopied(true)).catch(() => {})
  return <Flex direction="column" gap="14px">
    <Box>
      <Text {...LABEL}>URL</Text>
      {url ? <><Flex gap="8px" mt="4px"><Input readOnly value={url} fontFamily="mono" fontSize="12.5px" aria-label="Webhook URL" />
        <Button size="sm" variant="outline" onClick={copy}><Copy size={13} />{copied ? 'Copied' : 'Copy'}</Button></Flex>
        <Text fontSize="12.5px" color="warning.solid" mt="4px">Shown once — copy it now. Anyone with it can start this agent.</Text></>
        : <Flex align="center" gap="10px" mt="4px"><Text fontSize="13px" color="fg.muted" flex="1">
          {onNewUrl ? 'The URL was shown when it was made. Lost it? Make a new one — the old one stops working.' : 'The URL appears when you turn it on or test it.'}</Text>
          {onNewUrl && <Button size="sm" variant="outline" onClick={onNewUrl}><RotateCw size={13} />New URL</Button>}</Flex>}
      <Text fontSize="12.5px" color="fg.muted" mt="6px">POST a JSON body to it. Add <code>?wait=1</code> to get the answer back.{' '}
        {webhookReach(!!cloud)}</Text>
    </Box>
    <Box>
      <Text {...LABEL}>Prompt</Text>
      <Textarea mt="4px" rows={3} fontFamily="mono" fontSize="13px" value={prompt} onChange={e => onPrompt(e.target.value)}
        placeholder="Triage this new issue from {{issue.user}}: {{issue.title}}" aria-label="Prompt template" />
      <Text fontSize="12.5px" color="fg.muted" mt="4px">Fields from the JSON body as <code>{'{{issue.title}}'}</code>; <code>{'{{body}}'}</code> for all of it. Empty: the whole body is sent.</Text>
    </Box>
    <Flex gap="12px" wrap="wrap">
      <Box flex="1 1 260px"><Text {...LABEL}>Try a body</Text>
        <Textarea mt="4px" rows={6} fontFamily="mono" fontSize="12px" value={sample} onChange={e => onSample(e.target.value)} aria-label="Sample body" /></Box>
      <Box flex="1 1 260px"><Text {...LABEL}>Prompt it would send</Text>
        <Box mt="4px" p="10px 12px" bg="bg.subtle" borderRadius="8px" fontSize="13px" whiteSpace="pre-wrap" overflowWrap="anywhere" minH="120px">
          {renderPrompt(prompt, payload)}</Box></Box>
    </Flex>
  </Flex>
}
