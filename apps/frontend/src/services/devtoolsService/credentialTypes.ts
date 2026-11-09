// The project's credential health, as `GET /projects/{id}/credentials/` serves it. Names and
// flags only: no response ever carries a secret.
export interface CredentialStatus {
  github_set: boolean
  anthropic_set: boolean
  github_valid: boolean
  anthropic_valid: boolean
  github_validated_at: string | null
  github_token_scopes: string[]
  anthropic_validated_at: string | null
  last_validation_error: string
  github_repo: string
  // WHICH non-Anthropic providers have a key ('openai', …) — names only, never
  // values. An older backend omits it → undefined.
  provider_keys_set?: string[]
  // The backend itself holds a Claude subscription token (nothing can ask Anthropic about it).
  subscription_set?: boolean
  /** The project's own server is stored and every model its AI names there passed Test server. */
  endpoint_ready?: boolean
  /** The providers the project's resolved AI runs on (`endpoint` = its own server); empty
   *  when no AI is selected. */
  harness_providers?: string[]
  /** What the last run said about the stored subscription token: when it worked, or the
   *  sentence it was refused with. Absent on a backend that keeps no separate answer. */
  subscription_validated_at?: string | null
  subscription_error?: string
  // How the project pays for Claude, and whether a subscription may be chosen here at all
  // (the reason is the server's sentence). Absent on a server that predates the choice.
  model_access?: 'api_key' | 'subscription'
  subscription_available?: boolean
  subscription_unavailable_reason?: string
  // AI providers settings: each API key's ending, never the key ({openai: 'sk-…a3f9'}; anthropic
  // included), and each key's last vendor check.
  key_tails?: Record<string, string>
  provider_checks?: Record<string, CredentialCheck>
  /** The ChatGPT account agents sign in as; '' or absent when none. */
  chatgpt_account?: string
}

export interface CredentialCheck {
  /** null: the vendor could not be asked (network, unexpected answer). */
  ok: boolean | null
  at: string
  error: string
}

/** `GET /model-access/options/`: the same answer, before a project exists. */
export type ModelAccessOptions = Pick<CredentialStatus, 'subscription_available' | 'subscription_unavailable_reason'>
