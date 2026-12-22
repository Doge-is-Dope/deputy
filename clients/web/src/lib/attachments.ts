// Each file uploads as soon as it is picked (runtime attachments.py), large images shrunk first; messages name ids.

import { ApiError, api } from "@/lib/api"
import limits from "@/lib/attachment-limits.json"

// The runtime's limits. Photos, which the model reads, get MAX_BYTES and MAX_SIDE; other files MAX_KEPT (a PDF over
// MAX_BYTES is opened only by code).
export const MAX_FILES = limits.filesPerMessage
// Pasted text past what the runtime shows in full with a message goes as a text file instead.
export const PASTE_AS_FILE = limits.shownTextKiB * 1024
const MAX_BYTES = limits.imageMiB * 2 ** 20
const MAX_KEPT = limits.fileMiB * 2 ** 20
const MAX_SIDE = limits.imageSidePixels
const PHOTOS = ["image/jpeg", "image/png", "image/webp"]

/** An image the model looks at directly. Others (GIF, HEIC) are plain files. */
export const isPhoto = (type: string) => PHOTOS.includes(type)
const limit = (type: string) => (isPhoto(type) ? MAX_BYTES : MAX_KEPT)

/** The extension, since that is how people know file types. Empty if there is none. */
export function kindOf(name: string): string {
  const dot = name.lastIndexOf(".")
  return dot > 0 && name.length - dot <= 6
    ? name.slice(dot + 1).toUpperCase()
    : ""
}

// Shown as plain text, never rendered as a page, so no HTML or SVG here.
const TEXTS = ["txt", "md", "csv", "tsv", "json", "xml", "yaml", "yml", "log"]

/** How the side panel shows a file. Null means download it. */
export function previewOf(name: string): "image" | "pdf" | "text" | null {
  const kind = kindOf(name).toLowerCase()
  if (["png", "jpg", "jpeg", "webp"].includes(kind)) return "image"
  if (kind === "pdf") return "pdf"
  return TEXTS.includes(kind) ? "text" : null
}

/** Numbered like the runtime's attachments.py unique: report.xlsx, report (2).xlsx. */
export function unique(name: string, taken: ReadonlySet<string>) {
  const dot = name.lastIndexOf(".")
  const [stem, extension] =
    dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, ""]
  let chosen = name
  for (let number = 2; taken.has(chosen); number++)
    chosen = `${stem} (${number})${extension}`
  return chosen
}

/** UTF-16 by its byte order mark, UTF-8, or else Big5, as Taiwan's Excel saves a CSV. A character cut off at the
 * end is dropped rather than taken as a sign of another encoding. */
export function decoded(bytes: ArrayBuffer): string {
  const [first, second] = new Uint8Array(bytes.slice(0, 2))
  const read = (encoding: string, fatal = false) =>
    new TextDecoder(encoding, { fatal }).decode(bytes, { stream: true })
  if (first === 0xff && second === 0xfe) return read("utf-16le")
  if (first === 0xfe && second === 0xff) return read("utf-16be")
  try {
    return read("utf-8", true)
  } catch {
    return read("big5")
  }
}

export type Attachment = {
  key: string // this page's id, used while it uploads
  name: string
  kind: "image" | "file"
  preview: string | null // a data URL kept with the draft
  id: string | null // once the runtime has it
  // failed: worth retrying. rejected: unreadable or too large, so it can only be removed.
  state: "uploading" | "ready" | "failed" | "rejected"
}

/** `file` is the runtime's stored name, empty until the log arrives. A photo has its `preview` (null while none). */
export type Shown = { file: string; name: string; preview?: string | null }

/** By run, until its log names them a moment later, so only a few are kept. */
const sent = new Map<string, Shown[]>()

export function sentWith(run: string, attached?: Attachment[]): Shown[] {
  if (attached?.length) {
    sent.set(
      run,
      attached.map(({ name, kind, preview }) =>
        kind === "image" ? { file: "", name, preview } : { file: "", name }
      )
    )
    if (sent.size > 8) sent.delete(sent.keys().next().value!)
  }
  return sent.get(run) ?? []
}

/** An image over MAX_SIDE or MAX_BYTES is rotated upright and shrunk in its own format, or as WebP if still too
 * large (a PNG photo). */
async function prepared(file: File): Promise<Blob> {
  if (!isPhoto(file.type)) return file
  const bitmap = await createImageBitmap(file) // rotated upright by its EXIF orientation
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height))
  if (scale === 1 && file.size <= MAX_BYTES) {
    bitmap.close()
    return file
  }
  const canvas = new OffscreenCanvas(
    Math.round(bitmap.width * scale),
    Math.round(bitmap.height * scale)
  )
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  bitmap.close()
  const blob = await canvas.convertToBlob({ type: file.type, quality: 0.85 })
  return blob.size <= MAX_BYTES
    ? blob
    : canvas.convertToBlob({ type: "image/webp", quality: 0.85 })
}

// A preview fills a 56px tile at twice the pixels, so its shorter side is this long.
const PREVIEW_SIDE = 112

/** Rotated upright, small enough to keep with the draft. */
export async function thumbnail(file: File): Promise<string> {
  const bitmap = await createImageBitmap(file)
  const scale = Math.min(
    1,
    PREVIEW_SIDE / Math.min(bitmap.width, bitmap.height)
  )
  const canvas = new OffscreenCanvas(
    Math.round(bitmap.width * scale),
    Math.round(bitmap.height * scale)
  )
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  bitmap.close()
  const blob = await canvas.convertToBlob({ type: "image/webp", quality: 0.8 })
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(reader.result as string)
    reader.onerror = () => reject(reader.error)
    reader.readAsDataURL(blob)
  })
}

/** Photos are shrunk first, so they are checked after. */
export function refused(file: File): boolean {
  return !isPhoto(file.type) && file.size > limit(file.type)
}

/** "unreadable" (the browser or runtime can't read it) isn't worth retrying; "failed" (e.g. lost connection) is. */
export function failure(error: unknown): "size" | "unreadable" | "failed" {
  if (error instanceof Error && error.message === "size") return "size"
  if (error instanceof ApiError)
    return error.status === 413
      ? "size"
      : error.status === 400
        ? "unreadable"
        : "failed"
  // From createImageBitmap.
  if (error instanceof DOMException) return "unreadable"
  return "failed"
}

export async function uploaded(file: File): Promise<string> {
  await file.slice(0, 1).arrayBuffer() // a dropped folder can't be read and throws a DOMException (unreadable)
  const blob = await prepared(file)
  if (blob.size > limit(file.type)) throw new Error("size")
  return (await api.upload(blob, file.name)).id
}
