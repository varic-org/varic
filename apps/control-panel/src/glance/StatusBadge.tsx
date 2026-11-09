import { StatusBadge as UIStatusBadge } from '@varic/ui'
import { statusVisual, type StatusKey } from './status'

/** Pill badge: 11px, weight 600, status-colored. Renders status_label verbatim. */
export default function StatusBadge({ statusKey, label }: { statusKey: StatusKey; label: string }) {
  const v = statusVisual(statusKey)
  return <UIStatusBadge label={label || statusKey} color={v.color} fill={v.fill} />
}
