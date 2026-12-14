const store = new Map<string, unknown>()
const inflight = new Map<string, Promise<unknown>>()

export const peek = <T>(key: string) => store.get(key) as T | undefined

export function fresh<T>(key: string, fetcher: () => Promise<T>): Promise<T> {
  const k = key
  const running = inflight.get(k)
  if (running) return running as Promise<T>
  const request = fetcher().then(value => { store.set(k, value); return value })
    .finally(() => inflight.delete(k))
  inflight.set(k, request)
  return request
}

export const remember = (key: string, value: unknown) => { store.set(key, value) }
export const forget = (key: string) => { store.delete(key) }
