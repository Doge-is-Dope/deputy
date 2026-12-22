// Marks over an attached image, in the image's own pixels so the flattened copy matches at any display size.
// Comments are sent as text.

import { getStroke } from "perfect-freehand"

import { randomId } from "@/lib/id"

export type Point = [number, number]

// Fixed sRGB colours, not the theme's, since they go into the file.
export const COLORS = {
  red: "#ff3b30",
  yellow: "#ffcc00",
  green: "#34c759",
  blue: "#007aff",
  black: "#000000",
} as const
export type Color = keyof typeof COLORS

export type Shape = "rect" | "ellipse" | "arrow"
export type Tool = "pen" | Shape | "comment"

export type Mark =
  | {
      id: string
      kind: "pen"
      color: Color
      points: [number, number, number][]
    }
  | { id: string; kind: Shape; color: Color; from: Point; to: Point }
  // A numbered pin, sent as text and never drawn in. Its spot is a fraction (0 to 1) of width and height, the same on
  // any copy of the picture.
  | { id: string; kind: "comment"; at: Point; text: string }

/** `past` and `future` hold the marks for undo and redo. */
export type Markup = { marks: Mark[]; past: Mark[][]; future: Mark[][] }

export const EMPTY: Markup = { marks: [], past: [], future: [] }

/** Records one finished gesture. */
export function applied(markup: Markup, marks: Mark[]): Markup {
  return { marks, past: [...markup.past, markup.marks], future: [] }
}

export function undone(markup: Markup): Markup {
  const before = markup.past.at(-1)
  if (!before) return markup
  return {
    marks: before,
    past: markup.past.slice(0, -1),
    future: [markup.marks, ...markup.future],
  }
}

export function redone(markup: Markup): Markup {
  const [after, ...rest] = markup.future
  if (!after) return markup
  return { marks: after, past: [...markup.past, markup.marks], future: rest }
}

/** Line width as a fixed share of the image's long side. */
export function sizesFor(width: number, height: number) {
  return { line: Math.max(2, Math.round(Math.max(width, height) * 0.004)) }
}
export type Sizes = ReturnType<typeof sizesFor>

const n = (value: number) => Math.round(value * 100) / 100

/** A pen stroke's filled outline, smoothed and thinner where the pen moves faster. */
export function strokePath(points: [number, number, number][], line: number) {
  const outline = getStroke(points, {
    size: line * 1.6,
    thinning: 0.4,
    smoothing: 0.5,
    streamline: 0.4,
    simulatePressure: true,
  })
  if (outline.length < 2) return ""
  // Curves end at midpoints between outline points, which serve as control points.
  const [first, ...rest] = outline
  const parts = [`M${n(first[0])} ${n(first[1])}Q`]
  for (const [index, [x, y]] of outline.entries()) {
    const [nx, ny] = rest[index] ?? first
    parts.push(`${n(x)} ${n(y)} ${n((x + nx) / 2)} ${n((y + ny) / 2)}`)
  }
  return `${parts.join(" ")}Z`
}

/** With Shift: a square or circle, or an arrow at a multiple of 45°. */
export function constrained(
  kind: Shape,
  [x1, y1]: Point,
  [x2, y2]: Point
): Point {
  const dx = x2 - x1
  const dy = y2 - y1
  if (kind !== "arrow") {
    const side = Math.max(Math.abs(dx), Math.abs(dy))
    return [x1 + Math.sign(dx || 1) * side, y1 + Math.sign(dy || 1) * side]
  }
  const step = Math.PI / 4
  const angle = Math.round(Math.atan2(dy, dx) / step) * step
  const length = Math.hypot(dx, dy)
  return [x1 + Math.cos(angle) * length, y1 + Math.sin(angle) * length]
}

/** The arrowhead opens 30° each side; its length comes from the line width. */
export function shapePath(
  kind: Shape,
  [x1, y1]: Point,
  [x2, y2]: Point,
  line: number
) {
  if (kind === "rect") {
    // Corners rounded like the tool's icon: three line widths, never more than half the shorter side.
    const left = Math.min(x1, x2)
    const top = Math.min(y1, y2)
    const right = Math.max(x1, x2)
    const bottom = Math.max(y1, y2)
    const r = Math.min(line * 3, (right - left) / 2, (bottom - top) / 2)
    const arc = (x: number, y: number) =>
      `A${n(r)} ${n(r)} 0 0 1 ${n(x)} ${n(y)}`
    return `M${n(left + r)} ${n(top)}H${n(right - r)}${arc(right, top + r)}V${n(bottom - r)}${arc(right - r, bottom)}H${n(left + r)}${arc(left, bottom - r)}V${n(top + r)}${arc(left + r, top)}Z`
  }
  if (kind === "ellipse") {
    const rx = Math.abs(x2 - x1) / 2
    const ry = Math.abs(y2 - y1) / 2
    const cx = (x1 + x2) / 2
    const cy = (y1 + y2) / 2
    return `M${n(cx - rx)} ${n(cy)}A${n(rx)} ${n(ry)} 0 1 0 ${n(cx + rx)} ${n(cy)}A${n(rx)} ${n(ry)} 0 1 0 ${n(cx - rx)} ${n(cy)}Z`
  }
  const angle = Math.atan2(y2 - y1, x2 - x1)
  const head = Math.min(line * 5, Math.hypot(x2 - x1, y2 - y1) / 2)
  const wing = (turn: number) =>
    `${n(x2 - head * Math.cos(angle + turn))} ${n(y2 - head * Math.sin(angle + turn))}`
  return `M${n(x1)} ${n(y1)}L${n(x2)} ${n(y2)}M${wing(Math.PI / 6)}L${n(x2)} ${n(y2)}L${wing(-Math.PI / 6)}`
}

export type Comment = Extract<Mark, { kind: "comment" }>
export type Drawn = Exclude<Mark, Comment>

export const drawnOf = (marks: Mark[]) =>
  marks.filter((mark): mark is Drawn => mark.kind !== "comment")

/** In placing order, which is their numbering. */
export const commentsOf = (marks: Mark[]) =>
  marks.filter((mark): mark is Comment => mark.kind === "comment")

const percent = (share: number) => `${(share * 100).toFixed(1)}%`

const heading = (name: string) => `${name}：`
// Matches a retyped heading too: either colon, any spaces.
const headed = (line: string, name: string) => {
  const words = line.trim()
  return /[:：]$/.test(words) && words.slice(0, -1).trimEnd() === name
}
// A comment as written: number, position in percent, text. Read back allowing for retyped spaces; further lines
// are indented under it.
const WORDED =
  /^\d+\.\s*\(x:\s*(-?\d+(?:\.\d+)?)%,\s*y:\s*(-?\d+(?:\.\d+)?)%\)\s?(.*)$/
const INDENT = "   "
const within = (share: number) => Math.min(1, Math.max(0, share))

/** Under the picture's last heading, skipping blank lines. `end` is the line after the last comment. */
function placeOf(lines: string[], name: string) {
  const top = lines.findLastIndex((line) => headed(line, name))
  const found: { x: number; y: number; text: string }[] = []
  let end = top + 1
  for (let at = top + 1; top >= 0 && at < lines.length; at++) {
    const line = lines[at]
    const worded = WORDED.exec(line)
    if (worded)
      found.push({
        x: Number(worded[1]),
        y: Number(worded[2]),
        text: worded[3],
      })
    else if (found.length && line.startsWith(INDENT))
      found.at(-1)!.text += `\n${line.slice(INDENT.length)}`
    else if (line.trim()) break
    else continue
    end = at + 1
  }
  return { top, end, found }
}

/** Read back as pins: the draft is where comments are kept, so edits there are what shows. */
export function commentsIn(draft: string, name: string): Comment[] {
  return placeOf(draft.split("\n"), name).found.map(({ x, y, text }) => ({
    id: randomId(),
    kind: "comment",
    at: [within(x / 100), within(y / 100)], // kept on the picture, whatever the text says
    text,
  }))
}

/** Comments numbered under `name`, replacing the old ones (commentsIn) or appended after a blank line. With none
 * left, the heading goes too. */
export function withComments(draft: string, marks: Mark[], name: string) {
  const comments = commentsOf(marks).map(
    ({ at: [x, y], text }, index) =>
      `${index + 1}. (x: ${percent(x)}, y: ${percent(y)}) ${text.replaceAll("\n", `\n${INDENT}`)}`
  )
  const lines = draft.split("\n")
  const { top, end, found } = placeOf(lines, name)
  if (!comments.length && !found.length) return draft
  if (top < 0) {
    const block = [heading(name), ...comments].join("\n")
    return draft.trim() ? `${draft.trimEnd()}\n\n${block}` : block
  }
  if (comments.length)
    return [...lines.slice(0, top + 1), ...comments, ...lines.slice(end)].join(
      "\n"
    )
  const before = lines.slice(0, top)
  const after = lines.slice(end)
  if (before.at(-1) === "") before.pop()
  else if (after[0] === "") after.shift()
  return [...before, ...after].join("\n")
}

/** Relabels a picture's comments with the name its copy is sent under. */
export const relabelled = (draft: string, from: string, to: string) =>
  draft
    .split("\n")
    .map((line) => (headed(line, from) ? heading(to) : line))
    .join("\n")

/** Scaled from the top left, then shifted. */
export type View = { scale: number; x: number; y: number }
export const UNZOOMED: View = { scale: 1, x: 0, y: 0 }
export const MAX_SCALE = 8

/** The content still covers its box: never smaller, never off an edge. */
export function held(view: View, width: number, height: number): View {
  const scale = Math.min(MAX_SCALE, Math.max(1, view.scale))
  const clamp = (value: number, size: number) =>
    Math.min(0, Math.max(size - size * scale, value))
  return { scale, x: clamp(view.x, width), y: clamp(view.y, height) }
}

/** `at` (in the box) stays in place. */
export function zoomedAt(
  view: View,
  factor: number,
  [px, py]: Point,
  width: number,
  height: number
): View {
  const scale = Math.min(MAX_SCALE, Math.max(1, view.scale * factor))
  const ratio = scale / view.scale
  return held(
    { scale, x: px - (px - view.x) * ratio, y: py - (py - view.y) * ratio },
    width,
    height
  )
}

/** The image's name, marked once, as a PNG. */
export function markupName(name: string) {
  const dot = name.lastIndexOf(".")
  const stem = (dot > 0 ? name.slice(0, dot) : name).replace(/-markup$/, "")
  return `${stem}-markup.png`
}

/** Strokes and shapes drawn in at full size, as a PNG, with the paths the page draws. */
export async function flattened(
  image: Blob,
  marks: Drawn[],
  name: string
): Promise<File> {
  const bitmap = await createImageBitmap(image)
  const canvas = new OffscreenCanvas(bitmap.width, bitmap.height)
  const context = canvas.getContext("2d")!
  context.drawImage(bitmap, 0, 0)
  const sizes = sizesFor(bitmap.width, bitmap.height)
  bitmap.close()
  context.lineCap = "round"
  context.lineJoin = "round"
  for (const mark of marks) {
    const color = COLORS[mark.color]
    context.fillStyle = color
    context.strokeStyle = color
    if (mark.kind === "pen") {
      context.fill(new Path2D(strokePath(mark.points, sizes.line)))
    } else {
      context.lineWidth = sizes.line
      context.stroke(
        new Path2D(shapePath(mark.kind, mark.from, mark.to, sizes.line))
      )
    }
  }
  const blob = await canvas.convertToBlob({ type: "image/png" })
  return new File([blob], markupName(name), { type: "image/png" })
}
