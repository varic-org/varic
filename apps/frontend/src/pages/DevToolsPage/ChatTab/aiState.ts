/** Can this chat's workspace answer? 'loading' until what it holds is read, 'unknown' when that
 *  read failed, 'none' when nothing is connected. */
export type AiState = 'loading' | 'unknown' | 'ready' | 'none'

/** `providers` as useChatModels holds it: null while asked, undefined when the read failed.
 *  `current`: the answer is this scope's, not the one just left. */
export function aiStateOf(providers: string[] | null | undefined, current: boolean): AiState {
  if (!current || providers === null) return 'loading'
  if (providers === undefined) return 'unknown'
  return providers.length > 0 ? 'ready' : 'none'
}
