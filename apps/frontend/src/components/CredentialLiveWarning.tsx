// The one box that says "it is saved, and this session cannot use it".
//
// Rendered by BOTH surfaces (the credentials modal's Claude and ChatGPT blocks, and
// the connect dialog) so the two can never drift into contradicting each other about
// the same fact. All words come from credentialLive.ts; all anatomy from WarningBox.
// What is left here — the whole file — is the reason → copy lookup, which is the only
// part specific to a credential.
//
// It carries no `announce`: how loudly a caveat is said is a property of the LIVE
// REGION, and a region only announces if it was mounted before the words arrived.
// Both callers therefore wrap this in WarningBox's `WarningLive`, which is outside
// their `{caveat && …}` and so is already in the accessibility tree when the caveat
// lands. See the note on WarningLive for what that fixes.
import { WarningBox } from './WarningBox'
import { notLiveCopy } from './credentialLive'
import type { ConnKind, NotLiveReason } from '../types/providers'

export interface CredentialLiveWarningProps {
  reason: NotLiveReason
  kind: ConnKind
}

export function CredentialLiveWarning({ reason, kind }: CredentialLiveWarningProps) {
  const { title, body } = notLiveCopy(reason, kind)
  return <WarningBox title={title} body={body} />
}
