import React, { useState } from 'react'
import { Box, Code, Flex, Text, Input, Button, FileButton, PasswordInput } from '@varic/ui'
import { Check } from '@varic/ui/icons'
import type { Question } from './helpers'
import { cardSpans, compose, composerOther, isOtherOption, readyToSend, withComposerDraft } from './questionChoices'
import type { Choice, ComposedAnswer } from './questionChoices'
// ONE spelling of a file's size. It was a private copy here until the turn-output download
// row needed the same words; two formatters describing the same file is how '2 KB' and
// '2.0 KB' end up on one screen.
import { sizeText } from './turnFiles'

// ─── The questions block (plan §4, GUTTER BAR chrome) ────────────────────────────
//
// The terminal content of a turn that is COMPLETE. There is no spinner, no "waiting",
// no age-dependent state and nothing parked: the transcript is the state, so this block
// stays answerable for as long as it is on screen — today, or after a restart next week.
// The 3px accent bar means "needs you"; once answered it is replaced in place by the
// neutral-barred fold-back (AnswersFoldBack), which is the ONLY lifecycle this has.
//
// ONE primary action for the whole block. Per-question submits would turn a 2-question
// ask into two sends, and §4 gives the model exactly one answering turn.

export type { ComposedAnswer }

/** What answers a question of a picker's kind, in place of its options. */
export type Picker = (q: Question, choice: Choice, onChoice: (c: Choice) => void) => React.ReactNode

// Past this the hash is not computed and NOT claimed: reading a multi-gigabyte file into
// one ArrayBuffer to print eight characters is a bad trade, and a fabricated digest is a
// worse one. The row then shows name · size, which is still the check the user is making.
const DIGEST_MAX_BYTES = 256 * 1024 * 1024

async function fileFacts(file: File): Promise<string> {
  const head = `${file.name} · ${sizeText(file.size)}`
  if (file.size > DIGEST_MAX_BYTES || !globalThis.crypto?.subtle) return head
  try {
    const buf = await crypto.subtle.digest('SHA-256', await file.arrayBuffer())
    const hex = [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('')
    return `${head} · sha256 ${hex.slice(0, 4)}…${hex.slice(-4)}`
  } catch {
    return head
  }
}

const CAPS = {
  fontFamily: 'body',
  fontSize: '10px',
  fontWeight: 600,
  letterSpacing: '0.08em',
  textTransform: 'uppercase',
} as const

// A question that says `multi` draws a checkbox (any number) or a radio (exactly one) mark.
function Mark({ multi, on }: { multi: boolean; on: boolean }) {
  return (
    <Box as="span" aria-hidden="true" display="inline-flex" alignItems="center" justifyContent="center" flexShrink={0}
      w="14px" h="14px" borderRadius={multi ? '4px' : 'full'} borderWidth={on && !multi ? '4px' : '1.5px'}
      borderColor={on ? 'accent.solid' : 'border.emphasis'} bg={on && multi ? 'accent.solid' : 'transparent'} color="fg.onAccent">
      {on && multi && <Check size={10} strokeWidth={3} />}
    </Box>
  )
}

export function OptionRow({
  option,
  pressed,
  dimmed,
  multi,
  onPress,
}: {
  option: Question['options'][number]
  pressed: boolean
  dimmed: boolean
  multi?: boolean
  onPress: () => void
}) {
  const marked = typeof multi === 'boolean'
  return (
    <Flex
      as="button"
      onClick={onPress}
      role={marked ? (multi ? 'checkbox' : 'radio') : undefined}
      aria-checked={marked ? pressed : undefined}
      aria-pressed={marked ? undefined : pressed}
      direction="column"
      align="flex-start"
      gap="2px"
      w="100%"
      px="11px"
      py="8px"
      textAlign="left"
      cursor="pointer"
      borderRadius="6px"
      border="1px solid"
      borderColor={pressed ? 'accent.solid' : 'border.default'}
      bg={pressed ? 'accent.subtle' : 'transparent'}
      opacity={dimmed ? 0.5 : 1}
      transition="background 0.15s, border-color 0.15s, opacity 0.15s"
      _hover={{ bg: pressed ? 'accent.subtle' : 'bg.hover', borderColor: 'accent.solid' }}
      _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '2px' }}
    >
      <Flex align="center" gap="8px" wrap="wrap">
        {marked && <Mark multi={!!multi} on={pressed} />}
        <Text fontFamily="body" fontSize="13px" fontWeight={650} color="fg.default" lineHeight="1.45">
          {/* Rendered as the question renders it: `old` is code, never raw backticks. */}
          <CardText text={option.label} />
        </Text>
        {/* The word is IN the accessible name (it is real text inside the button), so the
            recommendation never depends on the badge's colour alone. */}
        {option.recommended && (
          <Text
            as="span"
            {...CAPS}
            fontSize="9.5px"
            fontWeight={700}
            letterSpacing="0.07em"
            color="accent.solid"
            bg={pressed ? 'transparent' : 'accent.subtle'}
            border={pressed ? '1px solid' : '1px solid transparent'}
            borderColor={pressed ? 'accent.solid' : 'transparent'}
            borderRadius="9999px"
            px="8px"
            py="1px"
          >
            Recommended
          </Text>
        )}
      </Flex>
      {option.recommended && option.evidence && (
        <Text fontFamily="body" fontSize="12px" color="fg.muted" lineHeight="1.45">
          <CardText text={option.evidence} />
        </Text>
      )}
    </Flex>
  )
}

// Words from the server: `backticked` runs are code, a spaced "--" a dash (`cardSpans`).
function CardText({ text }: { text: string }) {
  return (
    <>
      {cardSpans(text).map((s, i) => s.code
        ? <Code key={i} textStyle="codeSmall" bg="transparent" p="0" color="inherit" wordBreak="break-word">{s.text}</Code>
        : <Text as="span" key={i}>{s.text}</Text>)}
    </>
  )
}

// The EARNED evidence line: what varic actually ran, and what came back. It sits under
// the question and above the controls, because it is the reason the question exists.
function HitLine({ hit }: { hit: NonNullable<Question['hit']> }) {
  return (
    <Box mb="8px">
      <Text fontFamily="body" fontSize="12px" color="fg.muted" mb="3px">It hit this:</Text>
      <Code display="block" textStyle="codeSmall" bg="transparent" p="0" color="fg.default"
        whiteSpace="pre-wrap" wordBreak="break-word">{hit.cmd}</Code>
      <Code display="block" textStyle="codeSmall" bg="transparent" p="0" color="fg.default"
        whiteSpace="pre-wrap" wordBreak="break-word">{hit.error}</Code>
    </Box>
  )
}

// Where it goes, said before it is typed. Local and cloud are different promises and the
// question has to make the right one — the copy is the caller's (`lands_in`).
function LandsIn({ text }: { text: string }) {
  return <Text fontFamily="body" fontSize="11px" color="fg.muted" mt="5px">{text}</Text>
}

function SecretField({ q, value, onChange }: {
  q: Question
  value: string
  onChange: (v: string) => void
}) {
  return (
    <Box>
      <PasswordInput
        value={value}
        onChange={e => onChange(e.target.value)}
        placeholder={q.options[0]?.label || 'Paste it here'}
        aria-label={`${q.text} — the value stays masked`}
        fontFamily="body"
        fontSize="13px"
        h="auto"
        px="9px"
        py="6px"
        borderRadius="6px"
        _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '2px' }}
      />
      {q.lands_in && <LandsIn text={q.lands_in} />}
    </Box>
  )
}

function FileField({ q, chosen, onFile }: {
  q: Question
  chosen: string
  onFile: (f: File) => void
}) {
  // Chosen REPLACES the picker — the facts are the whole point of the row, and a picker
  // still sitting beside them invites the second pick that undoes the first by accident.
  if (chosen) {
    return (
      <Flex align="center" gap="7px" px="11px" py="8px" borderRadius="6px" border="1px solid"
        borderColor="accent.solid" bg="accent.subtle">
        <Box as="span" display="inline-flex" color="accent.solid" flexShrink={0} aria-hidden="true">
          <Check size={13} />
        </Box>
        <Code textStyle="codeSmall" bg="transparent" p="0" color="fg.default"
          wordBreak="break-all">{chosen}</Code>
      </Flex>
    )
  }
  return (
    <Box>
      <FileButton
        onFiles={files => { if (files[0]) onFile(files[0]) }}
        variant="ghost"
        w="100%"
        justifyContent="flex-start"
        h="auto"
        minH="auto"
        px="11px"
        py="8px"
        borderRadius="6px"
        border="1px solid"
        borderColor="border.default"
        bg="transparent"
        fontFamily="body"
        fontSize="13px"
        fontWeight={650}
        color="fg.default"
        _hover={{ bg: 'bg.hover', borderColor: 'accent.solid' }}
        _focusVisible={{ outline: '2px solid', outlineColor: 'focusRing', outlineOffset: '2px' }}
      >
        {q.options[0]?.label || 'Choose a file…'}
      </FileButton>
      {q.lands_in && <LandsIn text={q.lands_in} />}
    </Box>
  )
}

const GhostAction = ({ children, onClick, pressed, disabled }: {
  children: React.ReactNode
  onClick: () => void
  pressed?: boolean
  disabled?: boolean
}) => (
  <Button
    variant="ghost"
    onClick={onClick}
    disabled={disabled}
    aria-pressed={pressed}
    h="auto"
    minH="auto"
    px="6px"
    py="2px"
    fontSize="12px"
    fontWeight={400}
    color={pressed ? 'fg.default' : 'fg.muted'}
    _hover={{ bg: 'bg.hover', color: 'fg.default' }}
  >
    {children}
  </Button>
)

export const QuestionsBlock = React.memo(function QuestionsBlock({
  questions,
  disabled,
  otherViaComposer,
  closed,
  pickers,
  start,
  onSubmit,
}: {
  questions: Question[]
  /** A turn is in flight (or the surface is read-only) — the block stays fully
      visible and selectable; only the send is held, because a send that silently
      no-ops is the dead UI R6 forbids. */
  disabled?: boolean
  /** The surface's own composer takes a typed answer, so the block draws no field of its own:
   *  an "other" option picked here answers with the composer's draft, cleared once sent. */
  otherViaComposer?: { draft: string; clear: () => void }
  /** Withdrawn unanswered (the run finished first): folded to this muted sentence, no bar —
   *  nothing is waiting on the person any more. */
  closed?: string
  pickers?: Partial<Record<NonNullable<Question['kind']>, Picker>>
  /** Choices already made when the block opens, by question id. */
  start?: Record<string, Choice>
  onSubmit: (answers: ComposedAnswer[]) => void
}) {
  const [choices, setChoices] = useState<Record<string, Choice>>(start ?? {})
  const [otherOpen, setOtherOpen] = useState<Record<string, boolean>>({})
  const [inlineOther, setInlineOther] = useState<Record<string, string>>({})

  const choiceOf = (qid: string): Choice => choices[qid] ?? { kind: 'none' }
  const set = (qid: string, c: Choice) => setChoices(prev => ({ ...prev, [qid]: c }))

  // Exactly one of option / other / skip can mean something per question — the same
  // resolution the server does, decided here so the fold-back cannot disagree with it.
  const pressOption = (qid: string, oid: string, multi?: boolean) => {
    const cur = choiceOf(qid)
    if (multi) {
      const ids = cur.kind === 'options' ? cur.ids : []
      const next = ids.includes(oid) ? ids.filter(i => i !== oid) : [...ids, oid]
      set(qid, next.length ? { kind: 'options', ids: next } : { kind: 'none' })
    } else set(qid, cur.kind === 'option' && cur.id === oid ? { kind: 'none' } : { kind: 'option', id: oid })
    setOtherOpen(prev => ({ ...prev, [qid]: false }))
  }

  const toggleOther = (qid: string) => {
    const open = !otherOpen[qid]
    setOtherOpen(prev => ({ ...prev, [qid]: open }))
    if (open) set(qid, { kind: 'other', text: choiceOf(qid).kind === 'other' ? (choiceOf(qid) as { text: string }).text : '' })
    else if (choiceOf(qid).kind === 'other') set(qid, { kind: 'none' })
  }

  const toggleSkip = (qid: string) => {
    set(qid, choiceOf(qid).kind === 'skip' ? start?.[qid] ?? { kind: 'none' } : { kind: 'skip' })
    setOtherOpen(prev => ({ ...prev, [qid]: false }))
  }

  // Nothing chosen is never an answer: Send waits for every question (`readyToSend`).
  // The composer answers only a lone "other" pick; with several, each draws its own field.
  const viaComposer = otherViaComposer ? composerOther(questions, choices) : null
  const effective = otherViaComposer ? withComposerDraft(questions, choices, otherViaComposer.draft, inlineOther) : choices
  const ready = readyToSend(questions, effective)
  const inlineFor = (q: Question): boolean => {
    const c = choiceOf(q.id)
    return Boolean(otherViaComposer) && !viaComposer && c.kind === 'option'
      && isOtherOption(q.options.find(o => o.id === c.id)?.label ?? '')
  }
  const send = () => {
    if (disabled || !ready) return
    onSubmit(compose(questions, effective))
    if (viaComposer) otherViaComposer?.clear()
  }
  const skipAll = () => { if (!disabled) onSubmit(questions.map(q => ({ id: q.id, skipped: true }))) }

  if (closed) {
    return (
      <Text fontFamily="body" fontSize="13px" color="fg.muted" lineHeight="1.5" mb="24px">
        {closed}
      </Text>
    )
  }

  return (
    <Flex justify="flex-start" mb="24px">
      <Box
        as="section"
        aria-label="Questions — answer and send in one message"
        w="100%"
        maxW="100%"
        borderLeft="3px solid"
        borderLeftColor="accent.solid"
        pl="14px"
        py="2px"
      >
        <Text as="span" display="block" {...CAPS} color="accent.solid" mb="10px">
          {questions.length > 1 ? `Questions · ${questions.length}` : 'Questions'}
        </Text>

        {questions.map((q, qi) => {
          const c = choiceOf(q.id)
          const skipped = c.kind === 'skip'
          const textId = `q-${q.id}-text`
          const picker = q.kind && pickers?.[q.kind]
          return (
            <Box key={q.id} role="group" aria-labelledby={textId} mb={qi === questions.length - 1 ? '0' : '16px'}>
              <Text id={textId} fontFamily="body" fontSize="14px" fontWeight={650} lineHeight="1.45" color="fg.default" mb="8px">
                <Text as="span" color="fg.muted" fontWeight={400} mr="4px">{qi + 1}.</Text>
                <CardText text={q.text} />
              </Text>
              {typeof q.multi === 'boolean' && (
                <Text fontFamily="body" fontSize="12px" color="fg.muted" mt="-4px" mb="8px">{q.multi ? 'Pick all that apply' : 'Pick one'}</Text>
              )}
              {q.hit && <HitLine hit={q.hit} />}
              {q.kind === 'secret' ? (
                <SecretField
                  q={q}
                  value={c.kind === 'secret' ? c.value : ''}
                  onChange={v => set(q.id, v ? { kind: 'secret', value: v } : { kind: 'none' })}
                />
              ) : q.kind === 'file' ? (
                <FileField
                  q={q}
                  chosen={c.kind === 'file' ? c.facts : ''}
                  onFile={f => {
                    set(q.id, { kind: 'file', file: f, facts: `${f.name} · …` })
                    fileFacts(f).then(facts => set(q.id, { kind: 'file', file: f, facts }))
                  }}
                />
              ) : picker ? picker(q, c, next => set(q.id, next)) : (
                <Flex direction="column" gap="6px" role={typeof q.multi === 'boolean' && !q.multi ? 'radiogroup' : undefined}
                  aria-labelledby={typeof q.multi === 'boolean' && !q.multi ? textId : undefined}>
                  {q.options.map(o => (
                    <OptionRow
                      key={o.id}
                      option={o}
                      pressed={c.kind === 'option' ? c.id === o.id : c.kind === 'options' && c.ids.includes(o.id)}
                      dimmed={skipped}
                      multi={q.multi}
                      onPress={() => pressOption(q.id, o.id, q.multi)}
                    />
                  ))}
                </Flex>
              )}
              {(otherOpen[q.id] || inlineFor(q)) && (
                <Box mt="8px">
                  <Input
                    value={inlineFor(q) ? inlineOther[q.id] ?? '' : c.kind === 'other' ? c.text : ''}
                    onChange={e => inlineFor(q)
                      ? setInlineOther(prev => ({ ...prev, [q.id]: e.target.value }))
                      : set(q.id, { kind: 'other', text: e.target.value })}
                    placeholder="Your answer…"
                    aria-label={`Your own answer to: ${q.text}`}
                    autoFocus
                    fontFamily="body"
                    fontSize="13px"
                    h="auto"
                    px="9px"
                    py="6px"
                    borderRadius="6px"
                  />
                </Box>
              )}
              <Flex align="center" gap="10px" mt="6px">
                {/* 'Other…' is meaningless against a secret box or a file picker — there
                    is no other answer, only the value or none. */}
                {q.kind !== 'secret' && q.kind !== 'file' && !picker && !otherViaComposer && (
                  <GhostAction onClick={() => toggleOther(q.id)} pressed={!!otherOpen[q.id]}>Other…</GhostAction>
                )}
                <GhostAction onClick={() => toggleSkip(q.id)} pressed={skipped}>
                  {skipped ? 'Skipped — undo' : 'Skip'}
                </GhostAction>
              </Flex>
            </Box>
          )
        })}

        <Flex align="center" justify="space-between" mt="14px">
          <Button variant="solid" onClick={send} disabled={disabled || !ready} fontSize="13px" px="16px"
            title={ready ? undefined : viaComposer && !otherViaComposer?.draft.trim() ? 'Type your answer in the box below first' : 'Answer or skip each question first'}>
            Send answers
          </Button>
          <GhostAction onClick={skipAll} disabled={disabled}>Skip all</GhostAction>
        </Flex>
      </Box>
    </Flex>
  )
})
