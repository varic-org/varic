import { Box, Flex, Text, colors } from '../../design-system'
import { Button, Input } from '@varic/ui'
import { Plus, X } from '@varic/ui/icons'

/** Authoring the shape a skill hands back (R167).
 *
 *  A skill is a brief a HUMAN writes. Its declared shape was a seed-time database fact —
 *  the built-in lenses had one, and nothing a user wrote ever could. That made the graph
 *  the product ships unbuildable with your own skills: no shape means the step is not a
 *  reviewer (R157), gets no JSON contract (R158), and hands on nothing the next step can
 *  repeat over (R156).
 *
 *  The three modes are exactly what `shapes.parse_fields` can express, and no more. The
 *  language cannot represent "a container PLUS a top-level scalar" — once a container is
 *  declared, every later plain name is read as one of its item fields — so the editor
 *  does not offer that combination rather than letting someone write a shape that means
 *  something else than it looks like.
 */
export type Field = { name: string; type: string }
export type Shape =
  | { mode: 'text' }
  | { mode: 'object'; fields: Field[] }
  | { mode: 'list'; container: string; item: Field[]; extras: Field[] }

const clean = (f: Field[]) => f.filter(x => x.name.trim())
const entry = (f: Field) => (f.type.trim() ? `${f.name.trim()}:${f.type.trim()}` : f.name.trim())

/** Shape -> the `returns` strings the engine parses. */
export function serializeShape(s: Shape): string[] {
  if (s.mode === 'text') return []
  if (s.mode === 'object') return clean(s.fields).map(entry)
  if (!s.container.trim()) return []
  return [
    `${s.container.trim()}[]`,
    ...clean(s.item).map(entry),
    ...clean(s.extras).map(f => `${f.name.trim()}[]${f.type.trim() ? `:${f.type.trim()}` : ''}`),
  ]
}

/** The engine's `returns` -> Shape. Mirrors `shapes.parse_fields`, including the clause
 *  that a `name[]` following a plain scalar is an EXTRA list, not the container. */
export function parseShape(returns?: string[]): Shape {
  const raw = returns || []
  if (!raw.length) return { mode: 'text' }
  let container: string | undefined
  const item: Field[] = [], extras: Field[] = [], scalars: Field[] = []
  raw.forEach(s => {
    const [head, ...rest] = String(s).split(':')
    const name = head.trim(), type = rest.join(':').trim()
    if (name.endsWith('[]')) {
      const key = name.slice(0, -2)
      if (container === undefined && !scalars.length) container = key
      else extras.push({ name: key, type })
    } else if (container === undefined) scalars.push({ name, type })
    else item.push({ name, type })
  })
  if (container === undefined) return { mode: 'object', fields: scalars }
  return { mode: 'list', container, item, extras }
}

const LABEL = { fontSize: '11px', letterSpacing: '0.04em', textTransform: 'uppercase' as const, fontWeight: 700 }

function Rows({ rows, onChange, placeholder, typeHint }: {
  rows: Field[]; onChange: (r: Field[]) => void; placeholder: string; typeHint: string
}) {
  const set = (i: number, patch: Partial<Field>) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  return (
    <Box>
      {rows.map((r, i) => (
        <Flex key={i} gap="6px" mb="6px" align="center">
          <Input value={r.name} onChange={e => set(i, { name: e.target.value })}
            placeholder={placeholder} flex="1" fontSize="12.5px" aria-label="Field name" />
          <Input value={r.type} onChange={e => set(i, { type: e.target.value })}
            placeholder={typeHint} flex="1" fontSize="12.5px" aria-label="Field type" />
          <Box as="button" aria-label="Remove field" title="Remove" px="6px" cursor="pointer"
            color={colors.muted} onClick={() => onChange(rows.filter((_, j) => j !== i))}>
            <X size={13} />
          </Box>
        </Flex>
      ))}
      <Button variant="outline" fontSize="12px" px="10px" py="5px" h="auto"
        onClick={() => onChange([...rows, { name: '', type: '' }])}>
        <Flex align="center" gap="5px"><Plus size={12} /> Add field</Flex>
      </Button>
    </Box>
  )
}

export function ReturnsEditor({ value, onChange }: { value: Shape; onChange: (s: Shape) => void }) {
  const pick = (mode: Shape['mode']) => {
    if (mode === value.mode) return
    if (mode === 'text') return onChange({ mode: 'text' })
    if (mode === 'object') {
      // carry the fields across rather than making someone retype them
      const fields = value.mode === 'list' ? value.item : []
      return onChange({ mode: 'object', fields: fields.length ? fields : [{ name: '', type: '' }] })
    }
    const item = value.mode === 'object' ? value.fields : []
    onChange({ mode: 'list', container: '', item: item.length ? item : [{ name: '', type: '' }], extras: [] })
  }
  const tab = (mode: Shape['mode'], label: string) => (
    <Box as="button" key={mode} onClick={() => pick(mode)} px="10px" py="6px" fontSize="12.5px"
      cursor="pointer" borderRadius="7px" fontWeight={value.mode === mode ? 700 : 500}
      aria-pressed={value.mode === mode} aria-label={`Returns: ${label}`}
      bg={value.mode === mode ? colors.cardBg : 'transparent'}
      color={value.mode === mode ? colors.text : colors.muted}
      border={`1px solid ${value.mode === mode ? colors.border : 'transparent'}`}>{label}</Box>
  )
  const preview = serializeShape(value)
  return (
    <Box mb="14px">
      <Text {...LABEL} color={colors.muted} mb="6px">Returns</Text>
      <Flex gap="4px" mb="10px" p="3px" borderRadius="9px" bg={colors.sectionBg} display="inline-flex">
        {tab('text', 'Plain text')}
        {tab('object', 'One result')}
        {tab('list', 'A list of results')}
      </Flex>

      {value.mode === 'text' && (
        <Text fontSize="12px" color={colors.muted} lineHeight="1.55">
          The step replies in prose. Nothing downstream can address a field or run once per
          item — pick one of the other two if a later step needs to read this one.
        </Text>
      )}

      {value.mode === 'object' && (
        <>
          <Rows rows={value.fields} onChange={fields => onChange({ ...value, fields })}
            placeholder="e.g. verdict" typeHint="type (optional)" />
          <Text fontSize="11px" color={colors.muted} mt="8px" lineHeight="1.55">
            One object per run. A later step reads a field as <code>{'{{ step.verdict }}'}</code>.
          </Text>
        </>
      )}

      {value.mode === 'list' && (
        <>
          <Flex gap="8px" align="center" mb="8px">
            <Text fontSize="12.5px" color={colors.muted} flexShrink={0}>Call the list</Text>
            <Input value={value.container} onChange={e => onChange({ ...value, container: e.target.value })}
              placeholder="e.g. findings" maxW="220px" fontSize="12.5px" aria-label="List name" />
          </Flex>
          <Box pl="12px" borderLeft={`2px solid ${colors.border}`}>
            <Text fontSize="12px" color={colors.muted} mb="7px">
              Each {value.container.trim() || 'item'} has
            </Text>
            <Rows rows={value.item} onChange={item => onChange({ ...value, item })}
              placeholder="e.g. file" typeHint="text · number · text[]" />
          </Box>
          {value.extras.length > 0 && (
            <Box mt="10px">
              <Text fontSize="12px" color={colors.muted} mb="7px">Also returns these lists</Text>
              <Rows rows={value.extras} onChange={extras => onChange({ ...value, extras })}
                placeholder="e.g. left_out" typeHint="text" />
            </Box>
          )}
          {value.extras.length === 0 && (
            <Box as="button" mt="9px" fontSize="12px" color={colors.muted} cursor="pointer"
              onClick={() => onChange({ ...value, extras: [{ name: '', type: '' }] })}>
              + also return a second list
            </Box>
          )}
          <Text fontSize="11px" color={colors.muted} mt="10px" lineHeight="1.55">
            A later step can run <b>once per {value.container.trim() || 'item'}</b> — each one
            arrives whole — or read the list as <code>{`{{ step.${value.container.trim() || 'items'} }}`}</code>.
          </Text>
        </>
      )}

      {preview.length > 0 && (
        <Box mt="10px" p="7px 9px" borderRadius="7px" bg={colors.sectionBg}>
          <Text fontSize="10.5px" fontFamily="monospace" color={colors.muted} wordBreak="break-all">
            {JSON.stringify(preview)}
          </Text>
        </Box>
      )}
    </Box>
  )
}
