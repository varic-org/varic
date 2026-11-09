// A dialog opened from a dialog sits above it, backdrop and all (`@varic/ui` Modal): its backdrop
// dims the dialog it was opened from; Esc and an outside click close only the top one (Zag's
// layer stack, left on); focus goes back to the opener (Zag's restoreFocus, left on).
//
// Run: npm test -w apps/frontend
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { kind, load, mount, walk } from '../test-support/hook_runtime.mjs'

const UI = fileURLToPath(new URL('../../../packages/ui/src/', import.meta.url))
const { MODAL_Z, modalSlotRecipe } = await load(`${UI}theme/recipes/modal.recipe.ts`, { '@chakra-ui/react': { defineSlotRecipe: r => r } })

// The z-index a layer's slot resolves to, with the modal token at 1400.
const z = (slot, layer) => Function(`return ${MODAL_Z[slot].replace(/calc|var\(--modal-z\)/g, m => (m === 'calc' ? '' : '1400'))
  .replace(/var\(--layer-index, 0\)/g, String(layer))}`)()

test('each open dialog stacks above the last: its backdrop over the parent, under its own panel', () => {
  for (const layer of [0, 1, 2]) {
    assert.ok(z('backdrop', layer) < z('positioner', layer), `layer ${layer}: the backdrop is under its own dialog`)
    if (layer) assert.ok(z('backdrop', layer) > z('positioner', layer - 1), `layer ${layer}: the backdrop dims the dialog beneath`)
  }
  assert.equal(modalSlotRecipe.base.backdrop.zIndex, MODAL_Z.backdrop)
  assert.equal(modalSlotRecipe.base.positioner.zIndex, MODAL_Z.positioner)
})

test('every Modal portals its own backdrop, and closes on Esc and outside clicks only as the top layer', async () => {
  const D = new Proxy({}, { get: (_, k) => Object.defineProperty(p => p.children ?? null, 'name', { value: `Dialog.${k}` }) })
  const { Modal } = await load(`${UI}components/Modal.tsx`, {
    '@chakra-ui/react': { Dialog: D, Portal: function Portal(p) { return p.children }, useSlotRecipe: () => () => ({}) },
  })
  const root = mount(Modal, { open: true, onOpenChange() {}, children: 'x' }).tree
  assert.equal(root.type.name, 'Dialog.Root')
  // No `modal={false}`, no `trapFocus`/`restoreFocus` off: Zag's layer stack decides who closes.
  assert.deepEqual([root.props.closeOnEscape, root.props.closeOnInteractOutside, root.props.modal, root.props.restoreFocus], [true, true, undefined, undefined])
  const portal = [...walk(root)].find(n => kind(n) === 'Portal')
  assert.ok([...walk(portal)].some(n => kind(n) === 'Dialog.Backdrop'), 'its own backdrop, in its own portal')
})
