// The connect-a-provider transport this modal hands to useProviderConnections. One
// useMemo, lifted whole — it is called from exactly the position its const occupied,
// so the hook sequence is unchanged.
import { useMemo } from 'react'
import { credRejection } from '../../../components/ProviderConnections'
import type { ConnKind } from '../../../types/providers'
import type { ConnTransport } from '../../../hooks/useProviderConnections'
import { hasDesktopBridge } from './types'

function useConnTransport(isCloudFlow: boolean) {
  // AI access is a LIST of provider rows, added one at a time. A row exists only
  // because the user chose it; `connected` means a credential is parked in the MAIN
  // pending slot (it never reaches this renderer) ready to seal on Create — onto the new
  // project, or its workspace when the wizard named it (R616, `workspace_id`; a workspace
  // refusal lands it on the project). See ProviderConnections for the two behavioural rules.
  //
  // The machine itself is shared with the model picker's connect dialog
  // (useProviderConnections) — same epoch cancellation, same one-sign-in-at-a-time,
  // same paste lane. What is local to CREATE is the destination: a PENDING slot with
  // no project id yet, and a pasted credential that is HELD on the row until Create
  // seals it (no `save`), which is why the transport is built here.
  // A browser sign-in parks a SUBSCRIPTION credential — which only a local project can
  // use (cloud runs execute on our box and take an API key). So `start` needs both: the
  // bridge to exist, and this project to be heading for local. Desktop + Cloud used to
  // keep the sign-in wired, so a row that had already failed once could re-offer "Try
  // again" after the mode was switched and seal a subscription onto a cloud project.
  const connTransport = useMemo<ConnTransport>(() => ({
    start: !hasDesktopBridge
      ? undefined
      : isCloudFlow
      ? () => Promise.resolve({
        ok: false, code: 'unsupported',
        error: 'A cloud workspace runs on the Varic server — there is no browser to sign into. Paste an API key instead.',
      })
      // Only Claude's plan has a sign-in to capture; every other row takes a key.
      : (kind: ConnKind) => (kind === 'anthropic'
        ? window.varic!.generateSubscriptionTokenPending()
        : Promise.resolve({ ok: false, code: 'unsupported', error: 'This provider connects with an API key.' })),
    // Drop whatever MAIN is holding, so a removed or replaced row can never be
    // sealed anywhere at Create.
    clear: (kind: ConnKind) => {
      if (kind === 'anthropic') window.varic?.cancelPendingToken?.()
    },
    // Cloud is ALWAYS an API key; on this computer Claude's row takes its plan's token and every
    // other row a key (`credRejection` owns the per-plane, per-provider shape rule, and the
    // create payload asks it the same question through `payloadCredential`).
    reject: (kind: ConnKind, value: string) => credRejection(kind, value, isCloudFlow),
  }), [isCloudFlow])
  return connTransport
}

export { useConnTransport }
