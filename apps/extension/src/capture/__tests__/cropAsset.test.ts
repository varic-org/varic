import { NO_DIGEST, attachAsset, clearShelf, digestOf, shelveCrop, shelvedCrops } from '../cropAsset'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'
import { testDraft } from '../draftFixture'

// `attempts` is REQUIRED by `CropBytes` (cropImage.ts:35).
const crop = (bytes: number, w = 640, h = 400) => ({
  bytes: new Uint8Array(bytes).fill(7),
  media_type: 'image/webp',
  w,
  h,
  attempts: 1,
})

/**
 * The worker is stubbed at `chrome.runtime.sendMessage` — the SAME boundary the real code
 * uses, which is what lets these assert that the TOKEN never appears in either direction.
 * Nothing under src/background/ is imported here (bundleGuard.js fails the build if it is).
 *
 * `shelveCrop` now UPLOADS through this hop, so every test needs it: the stub is the server.
 */
let sent: Record<string, unknown>[] = []
let nextId = 0
let reply: (msg: Record<string, unknown>) => unknown

beforeEach(() => {
  clearShelf()
  sent = []
  nextId = 0
  reply = (msg) =>
    msg.kind === 'create-asset'
      ? { ok: true, asset_id: `as_server${nextId++}`, bytes: 1 }
      : { kept: true }
  ;(globalThis as unknown as { chrome: unknown }).chrome = {
    runtime: {
      sendMessage: (msg: Record<string, unknown>) => {
        sent.push(msg)
        return Promise.resolve(reply(msg))
      },
    },
  }
})

afterEach(() => {
  delete (globalThis as unknown as { chrome?: unknown }).chrome
})

/**
 * The rule the whole shape exists to hold: THE BYTES ARE NOT IN THE PACKET. The ingest
 * endpoint caps a submission at 1 MiB and rejects the whole thing over it, so a couple of
 * crops inlined as base64 would take an otherwise perfect build and fail it outright.
 */
describe('what rides the packet and what does not', () => {
  it('puts a reference on the packet and keeps the bytes off it', async () => {
    const draft = testDraft()
    const image = await shelveCrop(crop(48_000))
    attachAsset(draft, image)
    expect(draft.assets).toHaveLength(1)
    expect(draft.assets[0].bytes).toBe(48_000)
    expect('data_base64' in draft.assets[0]).toBe(false)
    expect(JSON.stringify(draft.assets).length).toBeLessThan(400)
  })

  it('keeps a whole packet of crops far under the 1 MiB ingest cap', async () => {
    const draft = testDraft()
    for (let i = 0; i < 12; i++) attachAsset(draft, await shelveCrop(crop(300_000)))
    // 12 crops of 300KB each is 3.6MB of pixels and about 3KB of packet.
    expect(JSON.stringify(draft.assets).length).toBeLessThan(4000)
  })

  it('is idempotent — one crop referenced twice is one asset', async () => {
    const draft = testDraft()
    const image = await shelveCrop(crop(1000))
    attachAsset(draft, image)
    attachAsset(draft, image)
    expect(draft.assets).toHaveLength(1)
  })

  it('ignores an absent image and an id nothing was shelved under', () => {
    const draft = testDraft()
    attachAsset(draft, { available: false, reason: 'off screen' })
    attachAsset(draft, { available: true, asset_id: 'as_nothing' })
    expect(draft.assets).toHaveLength(0)
  })
})

/**
 * UPLOAD-FIRST. The packet carries names, and a name is only worth carrying if it already
 * resolves — so the bytes go BEFORE the build exists, and the SERVER names them. The old
 * order (mint an id, declare it, submit, upload afterwards) let dispatch hand the build to
 * an agent while pixels were still in flight; every reader treats an unarrived asset as
 * ABSENT, so the mark reached the agent with no picture.
 */
describe('the bytes go first', () => {
  it('uploads at shelve time, with no build in the message at all', async () => {
    await shelveCrop(crop(2048), 'crop')
    const upload = sent.find((m) => m.kind === 'create-asset')
    expect(upload).toBeDefined()
    // NOTHING about a build: there is no build yet, which is the entire point.
    expect(upload).not.toHaveProperty('build_id')
    expect(upload?.role).toBe('crop')
    expect(upload?.sha256).toMatch(/^[0-9a-f]{64}$/)
    // The token never crosses this hop in either direction.
    expect(JSON.stringify(sent)).not.toMatch(/token|Bearer/i)
  })

  it('carries the pixels as base64 rather than a JSON-mangled Uint8Array', async () => {
    await shelveCrop(crop(64))
    const upload = sent.find((m) => m.kind === 'create-asset')
    // A Uint8Array through chrome.runtime.sendMessage arrives as {"0":1,"1":2,…}.
    expect(typeof upload?.data_base64).toBe('string')
    expect(upload?.data_base64).not.toContain('"0":')
  })

  it('takes the name from the SERVER, not from a client clock', async () => {
    const image = await shelveCrop(crop(10))
    expect(image.asset_id).toBe('as_server0')
    const second = await shelveCrop(crop(10))
    expect(second.asset_id).toBe('as_server1')
    expect(shelvedCrops()).toHaveLength(2)
  })

  it('a name only exists once its bytes are stored, so there is no pending state', async () => {
    const image = await shelveCrop(crop(10))
    expect(image.available).toBe(true)
    // `delivery`/'pending_upload' is GONE as a concept: an id in a packet is proof.
    expect('delivery' in image).toBe(false)
  })

  it('a refused upload makes a mark WITHOUT a picture, not a failed mark', async () => {
    reply = () => ({ ok: false, error: 'http_400', detail: 'nope', retryable: false })
    const draft = testDraft()
    const image = await shelveCrop(crop(10))
    expect(image.available).toBe(false)
    // Nothing shelved and nothing declared — the packet cannot name bytes that are not there.
    expect(shelvedCrops()).toHaveLength(0)
    attachAsset(draft, image)
    expect(draft.assets).toHaveLength(0)
  })

  it('a worker that is gone is the same outcome, not an exception', async () => {
    reply = () => {
      throw new Error('no worker')
    }
    ;(globalThis as unknown as { chrome: { runtime: { sendMessage: unknown } } }).chrome.runtime.sendMessage =
      () => Promise.reject(new Error('no worker'))
    const image = await shelveCrop(crop(10))
    expect(image.available).toBe(false)
    expect(shelvedCrops()).toHaveLength(0)
  })

  it('still mirrors to the worker for the PREVIEW after a successful upload', async () => {
    await shelveCrop(crop(10))
    // The shelf that remains is the thumbnail copy; the build's pixels are already stored.
    expect(sent.some((m) => m.kind === 'crop-save')).toBe(true)
  })
})

describe('the digest', () => {
  it('is a real sha-256 where one is available', async () => {
    const digest = await digestOf(new Uint8Array([1, 2, 3]))
    expect(digest).toMatch(/^[0-9a-f]{64}$/)
    // Pinned against a value computed outside this codebase: a self-consistent hash is not
    // evidence that the bytes hashed are the bytes anybody else would hash.
    expect(digest).toBe('039058c6f2c0cb492c533b0a4d14ef77cc0f78abccced5287d84a1a2011cfb81')
  })

  it('says so rather than faking one when subtle crypto is missing', async () => {
    const real = globalThis.crypto
    // http:// pages have no secure context, and the manifest injects on http too.
    Object.defineProperty(globalThis, 'crypto', { value: undefined, configurable: true })
    try {
      expect(await digestOf(new Uint8Array([1]))).toBe(NO_DIGEST)
      expect(NO_DIGEST).not.toMatch(/^[0-9a-f]{64}$/)
    } finally {
      Object.defineProperty(globalThis, 'crypto', { value: real, configurable: true })
    }
  })

  it('sends the sentinel up rather than omitting it', async () => {
    const real = globalThis.crypto
    Object.defineProperty(globalThis, 'crypto', { value: undefined, configurable: true })
    try {
      await shelveCrop(crop(10))
    } finally {
      Object.defineProperty(globalThis, 'crypto', { value: real, configurable: true })
    }
    // The server distinguishes "not provided" from "wrong", and accepts the first.
    expect(sent.find((m) => m.kind === 'create-asset')?.sha256).toBe(NO_DIGEST)
  })
})
