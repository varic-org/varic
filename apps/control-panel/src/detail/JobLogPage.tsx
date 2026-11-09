import { useEffect, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { createOpsClient, type RunJobDetail } from '@varic/shared'
import { Box, Flex, Text, Code, Link, Button } from '@varic/ui'
import { colors } from '../design-system'
import PageShell from '../components/PageShell'
import JobStatusBadge from './JobStatusBadge'
import { formatBytes } from './jobStatus'

const client = createOpsClient('/ops')

type LogState =
  | { status: 'loading' }
  | { status: 'ok'; text: string }
  | { status: 'empty' }
  | { status: 'error'; message: string }

function Meta({ job }: { job: RunJobDetail }) {
  return (
    <Flex align="center" gap="14px" mb="14px" wrap="wrap">
      <Code textStyle="code" fontSize="13px" fontWeight={600} color={colors.text}>
        {job.ticket_id}
      </Code>
      <JobStatusBadge status={job.status} />
      <Text textStyle="body" fontSize="12px" color={colors.muted}>{job.project_name}</Text>
      <Code textStyle="codeSmall" fontSize="11px" color={colors.muted}>
        {formatBytes(job.log_size_bytes)}
      </Code>
    </Flex>
  )
}

export default function JobLogPage() {
  const { jobId } = useParams()
  const navigate = useNavigate()
  const id = Number(jobId)

  const [job, setJob] = useState<RunJobDetail | null>(null)
  const [log, setLog] = useState<LogState>({ status: 'loading' })

  useEffect(() => {
    let alive = true
    client.job(id).then((j) => alive && setJob(j)).catch(() => {})
    client
      .jobLog(id)
      .then((text) => {
        if (!alive) return
        setLog(text ? { status: 'ok', text } : { status: 'empty' })
      })
      .catch((e: unknown) => {
        if (!alive) return
        const status = (e as { response?: { status?: number } })?.response?.status
        if (status === 404) setLog({ status: 'empty' })
        else setLog({ status: 'error', message: e instanceof Error ? e.message : 'load failed' })
      })
    return () => {
      alive = false
    }
  }, [id])

  return (
    <PageShell>
      <Flex justify="space-between" align="center" mb="14px">
        <Button
          variant="link"
          onClick={() => navigate(-1)}
          color={colors.muted}
          aria-label="back"
        >
          <Code textStyle="code" fontSize="12px" color="inherit">‹ back</Code>
        </Button>
        <Link
          href={client.jobLogUrl(id)}
          download={`job-${id}.log`}
          aria-label="download log"
          color={colors.accent}
          _hover={{ textDecoration: 'none' }}
        >
          <Code textStyle="code" fontSize="12px" color="inherit">↓ Download</Code>
        </Link>
      </Flex>

      {job && <Meta job={job} />}

      <Box
        border="1px solid"
        borderColor={colors.border}
        borderRadius="8px"
        bg={colors.cardBg}
        overflow="auto"
        maxH="72vh"
        p="14px"
      >
        {log.status === 'loading' && (
          <Text textStyle="code" fontSize="12px" color={colors.muted}>loading log…</Text>
        )}
        {log.status === 'empty' && (
          <Text textStyle="code" fontSize="12px" color={colors.muted}>
            {job && (job.status === 'running' || job.status === 'queued')
              ? 'still running — no log yet.'
              : 'No log captured for this job.'}
          </Text>
        )}
        {log.status === 'error' && (
          <Text textStyle="code" fontSize="12px" color={colors.riskOff}>{log.message}</Text>
        )}
        {log.status === 'ok' && (
          <Code
            as="pre"
            textStyle="code"
            display="block"
            fontSize="12px"
            lineHeight="1.5"
            color={colors.text}
            whiteSpace="pre-wrap"
            wordBreak="break-word"
            m="0"
          >
            {log.text}
          </Code>
        )}
      </Box>
    </PageShell>
  )
}
