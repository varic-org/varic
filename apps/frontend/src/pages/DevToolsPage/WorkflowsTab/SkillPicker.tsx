import { useState } from 'react'
import { Box, Flex } from '../../../design-system'
import { Select } from '@varic/ui'
import type { Skill } from '../../../services/skillService'
import type { CanvasPalette } from './workflowCanvas'

// ─── skills: a dropdown to add, a × to remove ─────────────────────────────────
// Was: every skill in the library as a toggle chip, selected and available
// differing only by a ✓ and a colour, growing without bound. You could not tell
// what was ON, and "remove" was indistinguishable from "add".
function SkillPicker({ skills, selected, pal, onChange }: {
  skills: Skill[]; selected: number[]; pal: CanvasPalette; onChange: (ids: number[]) => void
}) {
  const [draft, setDraft] = useState('')
  const available = skills.filter(s => !selected.includes(s.id))
  const add = (v: string) => { if (v) { onChange([...selected, Number(v)]); setDraft('') } }
  const remove = (id: number) => onChange(selected.filter(x => x !== id))
  return (
    <>
      {available.length > 0 && (
        <Select value={draft} onChange={e => add(e.target.value)} w="100%" fontSize="12.5px">
          <option value="">＋ Add a skill…</option>
          {available.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
        </Select>
      )}
      {selected.length > 0 && (
        <Flex wrap="wrap" gap="6px" mt="8px">
          {selected.map(id => {
            const skill = skills.find(s => s.id === id)
            // A skill deleted from the library still shows as a chip you can remove.
            // Dropping it silently would leave the node configured with something invisible.
            const name = skill ? skill.name : `Skill #${id}`
            return (
              <Flex key={id} align="center" gap="6px" px="10px" py="5px" borderRadius="20px"
                fontSize="12px" fontWeight={600} title={skill?.description}
                bg={pal.bandLabelBg} color={pal.purpleText} border={`1px solid ${pal.bandLabelBorder}`}>
                {name}
                <Box as="span" cursor="pointer" fontSize="13px" opacity="0.6" lineHeight="1"
                  aria-label={`Remove ${name}`} onClick={() => remove(id)}>×</Box>
              </Flex>
            )
          })}
        </Flex>
      )}
    </>
  )
}

export { SkillPicker }
