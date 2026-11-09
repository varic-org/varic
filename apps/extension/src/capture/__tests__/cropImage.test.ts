import { readFileSync } from 'node:fs'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { describe, expect, it, vi } from 'vitest'
import { CROP_ATTEMPTS, MAX_CROP_BYTES } from '../cropRect'
import { RING_COLOR, RING_RADIUS, RING_STROKE, cropFrame } from '../cropImage'
import type { DecodedFrame } from '../tabBitmap'

/**
 * WE MAKE THE CROP, so making one the server will take is our job. The upload endpoint
 * refuses anything over its cap with a 400, and a single-shot encode could produce one — a
 * full-width photographic region on a dense display. The designer found out after pressing
 * Build, about an image we chose the encoding for.
 *
 * `cropFrame` calls OffscreenCanvas, which no test environment here has, so the canvas is
 * stubbed and what is under test is the LADDER: does it stop at the first attempt that fits,
 * does it keep shrinking when one does not, and does it say something useful when nothing
 * does.
 */

function stubCanvas(sizeFor: (quality: number, w: number) => number) {
  const drawn: { w: number; h: number; quality: number }[] = []
  class FakeCanvas {
    width: number
    height: number
    constructor(w: number, h: number) {
      this.width = w
      this.height = h
    }
    getContext() {
      return { imageSmoothingQuality: '', drawImage: () => undefined }
    }
    async convertToBlob(opts: { type: string; quality: number }): Promise<Blob> {
      drawn.push({ w: this.width, h: this.height, quality: opts.quality })
      const size = sizeFor(opts.quality, this.width)
      return {
        type: opts.type,
        arrayBuffer: async () => new Uint8Array(size).buffer,
      } as unknown as Blob
    }
  }
  vi.stubGlobal('OffscreenCanvas', FakeCanvas)
  return drawn
}

function frame(): DecodedFrame {
  return { bitmap: {} as ImageBitmap, w: 2000, h: 1200 }
}

const RECT = { x: 0, y: 0, w: 800, h: 600 }

describe('a crop is encoded to fit', () => {
  it('stops at the first attempt when the first attempt fits', () => {
    const drawn = stubCanvas(() => 50_000)
    return cropFrame(frame(), RECT, 1).then((outcome) => {
      expect(outcome.ok).toBe(true)
      if (outcome.ok) expect(outcome.crop.attempts).toBe(1)
      // One encode, at the quality we actually want. A ladder that always ran to the end
      // would quadruple the cost of every crop for no gain.
      expect(drawn).toHaveLength(1)
      expect(drawn[0].quality).toBe(CROP_ATTEMPTS[0].quality)
    })
  })

  it('drops quality before it drops pixels', () => {
    // A designer cares more about which elements are legible than about artefacts, so half
    // scale — the step that loses text — must be the last resort rather than the first.
    let call = 0
    const drawn = stubCanvas(() => (call++ === 0 ? MAX_CROP_BYTES + 1 : 10_000))
    return cropFrame(frame(), RECT, 1).then((outcome) => {
      expect(outcome.ok).toBe(true)
      expect(drawn).toHaveLength(2)
      expect(drawn[1].w).toBe(drawn[0].w) // same pixels
      expect(drawn[1].quality).toBeLessThan(drawn[0].quality) // less quality
    })
  })

  it('shrinks when quality alone is not enough', () => {
    const overUntilSmaller = (_q: number, w: number) => (w >= 800 ? MAX_CROP_BYTES + 1 : 10_000)
    const drawn = stubCanvas(overUntilSmaller)
    return cropFrame(frame(), RECT, 1).then((outcome) => {
      expect(outcome.ok).toBe(true)
      expect(drawn[drawn.length - 1].w).toBeLessThan(drawn[0].w)
    })
  })

  it('never returns bytes over the cap', () => {
    stubCanvas(() => MAX_CROP_BYTES + 1)
    return cropFrame(frame(), RECT, 1).then((outcome) => {
      // The whole point: a crop we know will be refused is never handed on.
      expect(outcome.ok).toBe(false)
    })
  })

  it('says how close it got and what to do', () => {
    stubCanvas(() => 3 * 1024 * 1024)
    return cropFrame(frame(), RECT, 1).then((outcome) => {
      expect(outcome.ok).toBe(false)
      if (!outcome.ok) {
        expect(outcome.reason).toContain('3072KB')
        expect(outcome.reason).toContain('select a smaller area')
      }
    })
  })

  it('reports an off-screen region as off-screen, not as too large', () => {
    // These are different facts with different remedies, and one reason used to be given
    // for both. Advice that cannot work is worse than no advice.
    stubCanvas(() => 10_000)
    return cropFrame(frame(), { x: 9000, y: 9000, w: 10, h: 10 }, 1).then((outcome) => {
      expect(outcome.ok).toBe(false)
      if (!outcome.ok) expect(outcome.reason).toContain('off screen')
    })
  })
})

/**
 * The pick highlight ring (§6.2) is COMPOSITED IN THE ENCODER — never screenshotted off the
 * overlay, which `cleanShot` hides for exactly that reason. What is under test is that the
 * option threads through, the drawing happens between `drawImage` and `convertToBlob`, and
 * the command stream is a pure function of the input — with a real encoder, same commands
 * are same bytes.
 */
function stubRecordingCanvas(sizeFor: (quality: number, w: number) => number = () => 10_000) {
  const commands: Array<Record<string, unknown>> = []
  class FakeCanvas {
    width: number
    height: number
    constructor(w: number, h: number) {
      this.width = w
      this.height = h
    }
    getContext() {
      return {
        imageSmoothingQuality: '',
        strokeStyle: '',
        lineWidth: 0,
        drawImage: () => commands.push({ op: 'drawImage' }),
        beginPath: () => commands.push({ op: 'beginPath' }),
        roundRect(x: number, y: number, w: number, h: number, r: number) {
          commands.push({ op: 'roundRect', x, y, w, h, r })
        },
        stroke() {
          commands.push({ op: 'stroke', style: this.strokeStyle, width: this.lineWidth })
        },
      }
    }
    async convertToBlob(opts: { type: string; quality: number }): Promise<Blob> {
      commands.push({ op: 'convertToBlob', quality: opts.quality })
      const size = sizeFor(opts.quality, this.width)
      return {
        type: opts.type,
        arrayBuffer: async () => new Uint8Array(size).buffer,
      } as unknown as Blob
    }
  }
  vi.stubGlobal('OffscreenCanvas', FakeCanvas)
  return commands
}

describe('the highlight ring rides the encoder', () => {
  const RING = { x: 100, y: 100, w: 200, h: 150 }

  it('draws nothing extra when no ring is asked for', async () => {
    const commands = stubRecordingCanvas()
    const outcome = await cropFrame(frame(), RECT, 1)
    expect(outcome.ok).toBe(true)
    expect(commands.map((c) => c.op)).toEqual(['drawImage', 'convertToBlob'])
  })

  it('strokes the ring BETWEEN drawImage and convertToBlob, in the ring constants', async () => {
    const commands = stubRecordingCanvas()
    const outcome = await cropFrame(frame(), RECT, 1, { ring: RING })
    expect(outcome.ok).toBe(true)
    expect(commands.map((c) => c.op)).toEqual([
      'drawImage',
      'beginPath',
      'roundRect',
      'stroke',
      'convertToBlob',
    ])
    // scale 1, rect at the origin: CSS px land 1:1 on the canvas.
    expect(commands[2]).toEqual({ op: 'roundRect', x: 100, y: 100, w: 200, h: 150, r: RING_RADIUS })
    expect(commands[3]).toEqual({ op: 'stroke', style: RING_COLOR, width: RING_STROKE })
  })

  it('maps the ring through the same CSS→device arithmetic as the crop itself', async () => {
    const commands = stubRecordingCanvas()
    // 2× display: the source doubles, the canvas is the source, so the ring doubles too.
    await cropFrame({ bitmap: {} as ImageBitmap, w: 4000, h: 2400 }, RECT, 2, { ring: RING })
    const ring = commands.find((c) => c.op === 'roundRect')
    expect(ring).toMatchObject({ x: 200, y: 200, w: 400, h: 300 })
  })

  it('is deterministic — the same input produces the same command stream, hence bytes', async () => {
    const first = stubRecordingCanvas()
    await cropFrame(frame(), RECT, 1, { ring: RING })
    const second = stubRecordingCanvas()
    await cropFrame(frame(), RECT, 1, { ring: RING })
    expect(second).toEqual(first)
  })

  it('omits a ring the clamp leaves nothing of, and still delivers the crop', async () => {
    const commands = stubRecordingCanvas()
    const outcome = await cropFrame(frame(), RECT, 1, { ring: { x: 9000, y: 9000, w: 10, h: 10 } })
    expect(outcome.ok).toBe(true)
    expect(commands.some((c) => c.op === 'stroke')).toBe(false)
  })
})

describe('the cap matches the backend', () => {
  it('MAX_CROP_BYTES equals devtools/extension/assets.py MAX_ASSET_BYTES', () => {
    const here = dirname(dirname(fileURLToPath(import.meta.url)))
    const repoRoot = join(here, '..', '..', '..', '..')
    const py = readFileSync(join(repoRoot, 'services/backend/devtools/extension/assets.py'), 'utf8')
    const found = /^MAX_ASSET_BYTES = (.+)$/m.exec(py)
    expect(found, 'MAX_ASSET_BYTES not found in extension_assets.py').not.toBeNull()
    const server = (found as RegExpExecArray)[1]
      .split('*')
      .map((part) => Number(part.trim()))
      .reduce((a, b) => a * b, 1)
    expect(MAX_CROP_BYTES).toBe(server)
  })
})
