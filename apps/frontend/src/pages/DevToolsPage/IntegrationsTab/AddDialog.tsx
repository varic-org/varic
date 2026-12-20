// The ONE small dialog every door on the Integrations page opens — a vendor's form, or the
// by-address form. No grid, no search, no back arrow: the door already said what is being
// added, so the dialog holds only the fields for it.
//
// This is the install pane the browse dialog used to swap in after a card was picked, kept
// whole and given its own shell; the catalog pane in front of it is what was cut. A form
// reached from a row's `Replace` is the same dialog, opened over that record.
import { Modal, ModalBody } from '@varic/ui'
import type { Connection } from '../../../services/connectionTypes'
import type { CatalogEngine } from '../../../services/integrationsCatalogTypes'
import type { CatalogEntry } from './catalog'
import { GROUP_COPY } from './groups'
import { connectionService } from '../../../services/connectionService'
import { ByAddressForm } from './ByAddressForm'
import { InstallForm } from './InstallForm'

/** What the dialog is open FOR, or null. `form` is a card's fields over an existing row
 *  (Replace / Fix) or none (a door); `address` is the by-address form. */
export type Door =
  | { kind: 'form'; entry: CatalogEntry; row: Connection | null }
  | { kind: 'address' }

export interface AddDialogProps {
  door: Door | null
  onClose: () => void
  busy: boolean
  error: string
  /** What a long save is doing, under the form (`InstallForm`'s `note`). */
  note?: string
  /** The database engines the executing plane serves (R385), null until the catalog
   *  answers — the database form's Engine select. */
  engines: CatalogEngine[] | null
  /** `entry` is the card the values are for — the door's, or on the database form the card
   *  of the engine chosen in its select, which is what stamps `public_config.engine`. */
  onInstall: (entry: CatalogEntry, name: string, values: Record<string, string>) => void
  /** Save a server this project gave the ADDRESS of. A different write from `onInstall`:
   *  there is no card, no fields and no vendor — just a name, a URL and headers. */
  onInstallByAddress: (name: string, url: string, headers: string) => void
  /** The address asked for a sign-in: connect it that way instead. */
  onConnectByAddress: (name: string, url: string) => void
  /** A personal workspace (`isAppBackendHost()`) — whether this project's RUNS happen on this
   *  machine. See `addressWarning` for why this is not the tab's `isLocal`. */
  runsOnThisMachine: boolean
}

export function AddDialog({
  door, onClose, busy, error, note, engines, onInstall, onInstallByAddress, onConnectByAddress, runsOnThisMachine,
}: AddDialogProps) {
  // NAMED AFTER THE DOOR THAT OPENED IT, never after the card: the Data door adds "a
  // database", and a form titled with one vendor's name reads as if that vendor were the
  // only kind. A form over an existing row names the row.
  const label = door?.kind === 'address' ? GROUP_COPY.sources.door
    : !door ? ''
      : door.row ? `Replace ${door.row.name}`
        : door.entry.role === 'reads' ? GROUP_COPY.data.door
          : `Add ${door.entry.name}`
  return (
    <Modal open={door !== null} onOpenChange={o => { if (!o) onClose() }} size="lg" aria-label={label}>
      <ModalBody>
        {/* Mounted only while open, so a reopened dialog seeds its fields from the row it was
            opened over — never from whatever was half-typed last time. */}
        {door?.kind === 'address' && (
          <ByAddressForm
            runsOnThisMachine={runsOnThisMachine}
            busy={busy}
            error={error}
            onCancel={onClose}
            onSubmit={onInstallByAddress}
            onProbe={connectionService.signInProbe}
            onConnect={onConnectByAddress}
          />
        )}
        {door?.kind === 'form' && (
          <InstallForm
            title={label}
            entry={door.entry}
            existing={door.row}
            engines={engines}
            busy={busy}
            error={error}
            note={note}
            onCancel={onClose}
            onSubmit={(name, values, entry) => onInstall(entry, name, values)}
          />
        )}
      </ModalBody>
    </Modal>
  )
}
