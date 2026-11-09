// The conversation to re-open when the view goes board -> chat, or null. It reads the live
// binding (a ref), never a render's state: a room switch clears the binding in the same
// commit, and the state still holds the room it just left — re-opening THAT is the old
// workstream's chat showing in a new one.
export function conversationToReopen(
  prev: 'chat' | 'board',
  now: 'chat' | 'board',
  convParam: string | null,
  liveKey: string | null,
): string | null {
  if (prev !== 'board' || now !== 'chat' || convParam) return null
  return liveKey && !liveKey.startsWith('new:') ? liveKey : null
}
