/**
 * The scroll-to-latest button's glass (run-view.tsx) as a dome lens: flat in the middle, bending ever more steeply
 * toward the rim, which shows the page from further in. The edge has a fine dark line, darkest at the sides, and a
 * bright ring inside it at the top and bottom. A per-pixel shader draws the displacement map for run-view.tsx's SVG
 * filter and the light for light and dark mode. The queue card's rim bends the same way.
 * Only Chromium bends a backdrop with an SVG filter; Safari and Firefox drop the whole backdrop-filter and no CSS test
 * tells them apart, so the lens needs user agent client hints (Chromium only), else index.css's plain glass.
 */

// The button's size (size-8) and pixels per CSS px: four for the light, two for the map. The filter reads every map
// pixel each frame, so the coarser map costs a quarter as much and bends just as accurately.
export const SIZE = 32
const RES = 4
const MAP_RES = 2
// RIM: how far in the dome bends. DEEPEST: how far in the edge shows the page from, under the radius so it never
// reaches past the middle. POWER: how the bend grows toward the edge.
const RIM = 9.3
const DEEPEST = 13.1
const POWER = 2.6
// The edge's dark line: darkness at the sides, the fraction kept at top and bottom, width.
const LINE = 0.45
const LINE_TOP = 0.3
const LINE_WIDTH = 0.22
// The bright ring: strength (above 1 holds full white over more of its width), position, width, fraction at the sides.
const RING = 1.6
const RING_AT = 0.7
const RING_WIDTH = 0.25
const RING_SIDE = 0.08
// Brightening toward the top and bottom: amount, and CSS px in from the ring.
const SHEEN = 0.55
const SHEEN_WIDTH = 3
// Dark mode's fraction of the ring and of the brightening.
const DARK_RING = 0.5
const DARK_SHEEN = 0.25

export const LENSED =
  typeof navigator !== "undefined" && "userAgentData" in navigator

export type Lens = {
  /** Alpha holds the x shift and grey the y shift, 0.5 for none. Chromium converts a map's colours to a wide-gamut
   * display's, which bends a coloured map sideways; alpha and grey survive. */
  map: string
  /** The dark line and the bright ring over the rim. */
  glint: string
  /** Dark mode: only the ring and brightening, dimmer. */
  glintDark: string
  rim: Rim
  /** feDisplacementMap's scale: the largest shift of either map, both directions, in CSS px. */
  scale: number
}

/** How far inward (CSS px) the glass shows the page from at `edge` CSS px in: none in the middle, most at the edge. */
export function bend(edge: number): number {
  if (edge >= RIM) return 0
  return DEEPEST * (1 - Math.max(edge, 0) / RIM) ** POWER
}

type Fragment = (nx: number, ny: number, edge: number) => number[]

/** Size in CSS px; `at` gives a point's nearest edge's outward direction and its distance in (negative outside). */
type Piece = {
  width: number
  height: number
  at: (x: number, y: number) => [nx: number, ny: number, edge: number]
}

const disc: Piece = {
  width: SIZE,
  height: SIZE,
  at(x, y) {
    const dx = x - SIZE / 2
    const dy = y - SIZE / 2
    const r = Math.hypot(dx, dy)
    return [dx / (r || 1), dy / (r || 1), SIZE / 2 - r]
  },
}

/** Runs `fragment` (RGBA in 0..1) per pixel at `res` pixels per CSS px. Null where there is no canvas. */
function shade(fragment: Fragment, piece = disc, res = RES): string | null {
  const columns = Math.round(piece.width * res)
  const rows = Math.round(piece.height * res)
  const canvas = document.createElement("canvas")
  canvas.width = columns
  canvas.height = rows
  const context = canvas.getContext("2d")
  if (!context) return null
  const image = context.createImageData(columns, rows)
  for (let py = 0; py < rows; py++) {
    for (let px = 0; px < columns; px++) {
      const color = fragment(...piece.at((px + 0.5) / res, (py + 0.5) / res))
      const i = (py * columns + px) * 4
      for (let k = 0; k < 4; k++)
        image.data[i + k] = Math.round(Math.min(Math.max(color[k], 0), 1) * 255)
    }
  }
  context.putImageData(image, 0, 0)
  return canvas.toDataURL()
}

/** Half the range each way is the deepest bend, so the scale is twice that. Past the edge it keeps the edge's bend,
 * so coarse pixels the edge cuts through don't read as flat glass. */
const pull: Fragment = (nx, ny, edge) => {
  const d = bend(edge) / DEEPEST
  const y = 0.5 - 0.5 * d * ny
  return [y, y, y, 0.5 - 0.5 * d * nx]
}

// The queue card (composer/queue.tsx) is rounded only on top; its bottom is under the composer. Its rim is the same
// along each side, so the map is five small pieces the filter stretches: nothing redraws as the card resizes, and
// the filter reads only the rim.
export const CARD_RADIUS = 16
const corner = (cx: number): Piece => ({
  width: CARD_RADIUS,
  height: CARD_RADIUS,
  at(x, y) {
    const dx = x - cx
    const dy = y - CARD_RADIUS
    const r = Math.hypot(dx, dy)
    return [dx / (r || 1), dy / (r || 1), CARD_RADIUS - r]
  },
})
export type Rim = {
  /** The top corners, each CARD_RADIUS square. */
  topLeft: string
  topRight: string
  /** CARD_RADIUS tall, stretched between the corners. */
  top: string
  /** CARD_RADIUS wide, stretched down from under the corners. */
  left: string
  right: string
}

function drawRim(): Rim | null {
  const R = CARD_RADIUS
  const pieces: Record<keyof Rim, Piece> = {
    topLeft: corner(R),
    topRight: corner(0),
    top: { width: 1, height: R, at: (_, y) => [0, -1, y] },
    left: { width: R, height: 1, at: (x) => [-1, 0, x] },
    right: { width: R, height: 1, at: (x) => [1, 0, R - x] },
  }
  const rim: Partial<Rim> = {}
  for (const name of Object.keys(pieces) as (keyof Rim)[]) {
    const image = shade(pull, pieces[name], MAP_RES)
    if (!image) return null
    rim[name] = image
  }
  return rim as Rim
}

const bump = (at: number, width: number, edge: number) =>
  Math.exp(-(((edge - at) / width) ** 2))

/** Ring and brightening over the dark line, as one grey and its alpha. */
const light = (dark: boolean) =>
  shade((nx, ny, edge) => {
    if (edge <= 0) return [1, 1, 1, 0]
    const line = dark
      ? 0
      : LINE *
        (LINE_TOP + (1 - LINE_TOP) * nx * nx) *
        bump(0.12, LINE_WIDTH, edge)
    const ring =
      Math.min(
        1,
        RING *
          (RING_SIDE + (1 - RING_SIDE) * ny * ny) *
          bump(RING_AT, RING_WIDTH, edge)
      ) * (dark ? DARK_RING : 1)
    const sheen =
      SHEEN *
      ny *
      ny *
      Math.exp(-Math.max(edge - RING_AT, 0) / SHEEN_WIDTH) *
      (dark ? DARK_SHEEN : 1)
    const white = 1 - (1 - ring) * (1 - sheen)
    const alpha = 1 - (1 - line) * (1 - white)
    // Only the pixel the edge cuts through fades; the button's rounding smooths the rest.
    const inside = Math.min(Math.max(edge * RES + 0.5, 0), 1)
    const grey = alpha ? white / alpha : 1
    return [grey, grey, grey, inside * alpha]
  })

/** Null where there is no canvas. */
export function drawLens(): Lens | null {
  const map = shade(pull, disc, MAP_RES)
  const glint = light(false)
  const glintDark = light(true)
  const rim = drawRim()
  return map && glint && glintDark && rim
    ? { map, glint, glintDark, rim, scale: 2 * DEEPEST }
    : null
}
