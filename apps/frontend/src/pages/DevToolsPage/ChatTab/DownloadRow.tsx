import { Flex, Link, Span } from '@varic/ui'
import { FileText, TriangleAlert } from '@varic/ui/icons'
import { colors } from '../../../design-system'
import type { TurnFile } from './turnFiles'
import { downloadLabel, failedText, isStored, nameParts, sizeText } from './turnFiles'

// WHAT THIS TURN WROTE — the download row under an answer (R412).
//
// IT IS THE ATTACHMENT CHIP, deliberately: same fill, same border, same 8px radius, same
// FileText at 14 as a file the PERSON attached one turn up. A file moving in either
// direction is the same object to the reader, so it wears the same thing; inventing a
// second file affordance would mean two looks for one idea and two places to restyle.
//
// It sits UNDER the answer and ABOVE the sources account and the cost line — the mockup's
// order, and the reading order: what was said, what came with it, where it came from, what
// it cost.
//
// A REFUSED FILE IS NOT A LINK. `write_output` returns to the model before the bytes are
// persisted, so by the time a full disk is discovered the answer already says the file
// exists. The reason goes exactly where the link would have been.
export function DownloadRow({ files }: { files: TurnFile[] }) {
  if (files.length === 0) return null
  return (
    <Flex gap="6px" wrap="wrap" mt="8px">
      {files.map(f => (isStored(f) ? (
        <Link
          key={f.id}
          href={f.url}
          download={f.name}
          display="inline-flex"
          alignItems="center"
          gap="6px"
          bg={colors.sectionBg}
          border={`1px solid ${colors.border}`}
          borderRadius="8px"
          px="8px"
          py="6px"
          maxW="360px"
          minW={0}
          color={colors.text}
          _hover={{ textDecoration: 'none', bg: 'bg.hover' }}
        >
          <FileText size={14} color={colors.muted} />
          <Span fontFamily="body" fontSize="12px" whiteSpace="nowrap" flexShrink={0}>
            {downloadLabel(f.name)}
          </Span>
          {/* Only the middle of a long name gives way: what kind of file it is and how big
              stay readable (seen: "Download a…  pdf-…" with the .pdf and size cut off). */}
          <Span fontFamily="body" fontSize="11px" color={colors.muted} whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis" minW={0}>
            {nameParts(f.name).stem}
          </Span>
          <Span fontFamily="body" fontSize="11px" color={colors.muted} whiteSpace="nowrap" flexShrink={0} ml="-6px">
            {`${nameParts(f.name).ext} · ${sizeText(f.size)}`}
          </Span>
        </Link>
      ) : (
        <Flex
          key={f.name}
          align="center"
          gap="6px"
          bg={colors.sectionBg}
          border={`1px solid ${colors.border}`}
          borderRadius="8px"
          px="8px"
          py="6px"
          maxW="360px"
        >
          <Span display="inline-flex" color="danger.solid" flexShrink={0} aria-hidden="true">
            <TriangleAlert size={14} />
          </Span>
          <Span fontFamily="body" fontSize="12px" color={colors.text} whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis">
            {f.name}
          </Span>
          <Span fontFamily="body" fontSize="11px" color="danger.solid" whiteSpace="nowrap" overflow="hidden" textOverflow="ellipsis">
            {failedText(f)}
          </Span>
        </Flex>
      )))}
    </Flex>
  )
}
