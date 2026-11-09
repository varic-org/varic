import { Fragment } from 'react'
import { Link, Text, Tooltip } from '@varic/ui'
import type { NumberSegment } from './nodeLogFormat'
import type { CanvasPalette } from './workflowCanvas'

/** The numbers line: ` · `-joined unless a segment says otherwise; a retry's "2 passes" in
 *  warning; a tip hangs a tooltip; an href is a link. The run panel's rows and header and
 *  the dock header all render through here, so one segment cannot read three ways. */
export function NumberSegments({ segs, pal }: { segs: NumberSegment[]; pal: Pick<CanvasPalette, 'accent' | 'warnText'> }) {
  return (
    <>
      {segs.map((s, i) => (
        <Fragment key={i}>
          {i === 0 ? '' : s.sep === '\n' ? <br /> : s.sep ?? ' · '}
          {s.href
            ? <Link href={s.href} target="_blank" rel="noreferrer" fontWeight={600} color={pal.accent} title={s.tip}>{s.text}</Link>
            : s.tip
            ? <Tooltip label={s.tip} placement="top"><Text as="span" textDecoration="underline dotted">{s.text}</Text></Tooltip>
            : <Text as="span" color={s.tone === 'warning' ? pal.warnText : undefined}>{s.text}</Text>}
        </Fragment>
      ))}
    </>
  )
}
