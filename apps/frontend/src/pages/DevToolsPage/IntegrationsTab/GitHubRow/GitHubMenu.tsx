import { Button, Menu, MenuContent, MenuItem, MenuSeparator, MenuTrigger } from '@varic/ui'
import { MoreHorizontal } from '@varic/ui/icons'
import { MENU_LABEL } from './rowState'
import type { MenuItem as Item } from './rowState'

export function GitHubMenu({ items, disabled, onChoose }: { items: Item[]; disabled: boolean; onChoose: (i: Item) => void }) {
  if (!items.length) return null
  return (
    <Menu>
      <MenuTrigger asChild>
        <Button variant="ghost" size="sm" px="8px" color="fg.muted" disabled={disabled} aria-label="GitHub actions">
          <MoreHorizontal size={14} />
        </Button>
      </MenuTrigger>
      <MenuContent>
        {items.map(i => [
          i === 'disconnect' && <MenuSeparator key="sep" />,
          <MenuItem key={i} value={i} onClick={() => onChoose(i)} color={i === 'disconnect' ? 'danger.solid' : undefined}>
            {MENU_LABEL[i]}
          </MenuItem>,
        ])}
      </MenuContent>
    </Menu>
  )
}
