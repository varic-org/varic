// What a press on one CONNECTION row does: ask the vendor, turn it off or on, remove it.
// Lifted out of the tab shell, which was at the 500-line wall; the shell still owns the list
// and hands in how to change it.
import { useState } from 'react'
import type { Dispatch, SetStateAction } from 'react'
import { connectionService } from '../../../services/connectionService'
import type { Connection } from '../../../services/connectionTypes'
import { rowGone } from './rowGone'

export interface ConnectionActionDeps {
  /** Only the local plane's routes read it; a workspace's page has none. */
  projectId?: number
  setConns: Dispatch<SetStateAction<Connection[]>>
  notify: (text: string) => void
  announceRow: (name: string, row: Connection) => void
  load: () => void
}

export function useConnectionActions({ projectId, setConns, notify, announceRow, load }: ConnectionActionDeps) {
  const [busyConn, setBusyConn] = useState<number | null>(null)
  const [checkingConn, setCheckingConn] = useState<number | null>(null)

  const checkConn = async (row: Connection) => {
    setCheckingConn(row.id);
    try {
      const updated = await connectionService.validate(row.id, projectId)
      setConns(cs => cs.map(c => (c.id === updated.id ? updated : c)))
      announceRow(row.name, updated)
    } catch (e) {
      if (!rowGone(e, row.name, load)) notify(`Couldn't check ${row.name} just now — try again.`)
    } finally {
      setCheckingConn(null)
    }
  }

  /**
   * Turn a connection off, or back on.
   *
   * Its own call, never a `PUT`: a PUT replaces the vendor config, so a toggle would have to
   * resend a host and a port this screen may not be holding, and a form save that omitted the
   * field would turn the connection back on. The row is re-read from the response rather than
   * patched locally — `acts` moves when a connection is turned off, and that is a property of
   * the GROUP which only the server can answer.
   */
  const setConnEnabled = async (row: Connection, enabled: boolean) => {
    setBusyConn(row.id);
    try {
      const updated = await connectionService.setEnabled(row.id, enabled, projectId)
      setConns(cs => cs.map(c => (c.id === updated.id ? updated : c)))
      notify(enabled
        ? `${row.name} is on again.`
        : `${row.name} is turned off. Its settings are kept; steps can't use it.`)
    } catch (e) {
      if (!rowGone(e, row.name, () => {})) notify(`Could not change ${row.name}. It is unchanged — try again.`)
    } finally {
      setBusyConn(null)
      load()
    }
  }

  const removeConn = async (row: Connection) => {
    setBusyConn(row.id);
    try {
      await connectionService.remove(row.id, projectId)
      notify(`${row.name} removed.`)
    } catch (e) {
      if (!rowGone(e, row.name, () => {})) notify(`Could not remove ${row.name}. It is unchanged — try again.`)
    } finally {
      setBusyConn(null)
      load()
    }
  }

  return { busyConn, checkingConn, checkConn, setConnEnabled, removeConn }
}
