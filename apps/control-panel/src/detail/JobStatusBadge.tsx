import { StatusBadge } from '@varic/ui'
import { jobStatusVisual } from './jobStatus'

export default function JobStatusBadge({ status }: { status: string }) {
  const v = jobStatusVisual(status)
  return <StatusBadge label={v.label} color={v.color} fill={v.fill} />
}
