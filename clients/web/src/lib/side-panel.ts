// The panel beside the conversation: the live view plus a tab per opened attachment. Held outside React, like
// drafts, so an attachment can be opened from wherever it is shown.

import { useLayoutEffect } from "react"

import type { Markup } from "@/lib/markup"
import { store } from "@/lib/store"

/** A sent message's file, or a draft's tile, whose upload may be replaced by a marked-up copy. */
export type Source =
  | { kind: "sent"; run: string; file: string; name: string }
  | { kind: "draft"; draft: string; key: string; name: string }

/** The conversation's small copy, shown while the file loads. */
export type Thumb = { src: string; width: number; height: number }

/** `markup` is null while the attachment is only shown. */
export type FileTab = {
  key: string
  source: Source
  markup: Markup | null
  thumb: Thumb | null
  writing: boolean // a comment is typed, not saved
}

export const COMPUTER = "computer"

export type Panel = {
  open: boolean
  tab: string // COMPUTER or a file tab's key
  desktop: string | null // null lets the page pick
  draft: string | null
  otherTabs: Record<string, string>
  files: FileTab[] // in tab order, as opened
  // Set while asking before discarding drawings.
  confirm: { key: string; then: "close" | "leave" } | null
  // Message picture tab → the composer tile of its marked-up copy, which marking it up again reuses.
  copies: Record<string, string>
}

export const CLOSED: Panel = {
  open: false,
  tab: COMPUTER,
  desktop: null,
  draft: null,
  otherTabs: {},
  files: [],
  confirm: null,
  copies: {},
}

export const keyOf = (source: Source) =>
  source.kind === "sent"
    ? `sent:${source.run}/${source.file}/${source.name}`
    : `draft:${source.key}`

/** A change since markup began (its first comments are already in the draft), or a comment being typed. */
export const unsaved = (file: FileTab) =>
  (file.markup?.past.length ?? 0) > 0 || file.writing

/** One already open is shown again; a new one goes at the end. */
export function opened(
  panel: Panel,
  source: Source,
  thumb: Thumb | null = null
): Panel {
  const key = keyOf(source)
  const files = panel.files.some((each) => each.key === key)
    ? panel.files
    : [...panel.files, { key, source, markup: null, thumb, writing: false }]
  return { ...panel, open: true, tab: key, files }
}

/** The one to the right among `shown`, else the left, else the computer. */
function neighbour(panel: Panel, key: string, shown: readonly string[]) {
  if (panel.tab !== key) return panel.tab
  const at = shown.indexOf(key)
  if (at < 0) return COMPUTER
  return shown[at + 1] ?? shown[at - 1] ?? COMPUTER
}

/** Removes a tab and its drawings at once. */
export function removed(
  panel: Panel,
  key: string,
  shown: readonly string[]
): Panel {
  return {
    ...panel,
    tab: neighbour(panel, key, shown),
    files: panel.files.filter((each) => each.key !== key),
    confirm: panel.confirm?.key === key ? null : panel.confirm,
  }
}

/** Asks first if it holds markup. `shown`: the file tabs in view, in order. */
export function closedFile(panel: Panel, key: string, shown: string[]): Panel {
  const file = panel.files.find((each) => each.key === key)
  if (!file) return panel
  if (unsaved(file)) return { ...panel, confirm: { key, then: "close" } }
  return removed(panel, key, shown)
}

/** Sets a tab's markup: changed, begun (empty), or left (null). */
export function marked(panel: Panel, key: string, markup: Markup | null) {
  return {
    ...panel,
    files: panel.files.map((each) =>
      each.key === key ? { ...each, markup } : each
    ),
  }
}

/** Leaves a tab's markup, asking first if something is drawn. */
export function left(panel: Panel, key: string): Panel {
  const file = panel.files.find((each) => each.key === key)
  if (!file) return panel
  if (unsaved(file)) return { ...panel, confirm: { key, then: "leave" } }
  return marked(panel, key, null)
}

/** Applies the answer to `confirm`: discard and go on, or keep things as they were. */
export function answered(panel: Panel, discard: boolean, shown: string[]) {
  const asked = panel.confirm
  if (!asked) return panel
  const cleared = { ...panel, confirm: null }
  if (!discard) return cleared
  return asked.then === "close"
    ? removed(cleared, asked.key, shown)
    : marked(cleared, asked.key, null)
}

/** Its messages' and draft's attachments; other conversations' tabs stay, out of sight. */
export function shownFiles(
  panel: Panel,
  runs: readonly string[],
  draft: string
) {
  return panel.files.filter(({ source }) =>
    source.kind === "sent" ? runs.includes(source.run) : source.draft === draft
  )
}

export function shownTab(panel: Panel, shown: FileTab[], draft = panel.draft) {
  const tab =
    draft === null || draft === panel.draft ? panel.tab : panel.otherTabs[draft]
  return shown.some((each) => each.key === tab) ? tab : COMPUTER
}

/** The selected tab stays with its conversation, like its files and draft. */
export function switched(panel: Panel, draft: string): Panel {
  if (panel.draft === draft) return panel
  const otherTabs = { ...panel.otherTabs }
  const tab = otherTabs[draft] ?? COMPUTER
  delete otherTabs[draft]
  if (panel.draft !== null) otherTabs[panel.draft] = panel.tab
  return { ...panel, draft, tab, otherTabs, confirm: null }
}

const panel = store<Panel>(CLOSED)

export const usePanel = panel.use
export const getPanel = panel.get

const change = (next: (panel: Panel) => Panel) => panel.set(next(panel.get()))

export function usePanelDraft(draft: string) {
  useLayoutEffect(() => {
    change((each) => switched(each, draft))
  }, [draft])
}

export const openFile = (source: Source, thumb?: Thumb) =>
  change((each) => opened(each, source, thumb))
export const setPanelOpen = (open: boolean) =>
  change((each) => ({ ...each, open }))
export const selectTab = (tab: string) => change((each) => ({ ...each, tab }))
/** Shows `desktop` when named, as a tab click or a wait on that computer does. */
export const showComputer = (draft?: string, desktop?: string) =>
  change((each) => {
    const shown = desktop === undefined ? each : { ...each, desktop }
    return draft === undefined || draft === each.draft
      ? { ...shown, open: true, tab: COMPUTER }
      : {
          ...shown,
          open: true,
          otherTabs: { ...each.otherTabs, [draft]: COMPUTER },
        }
  })
export const closeFile = (key: string, shown: string[]) =>
  change((each) => closedFile(each, key, shown))
export const setMarkup = (key: string, markup: Markup | null) =>
  change((each) => marked(each, key, markup))
export const leaveMarkup = (key: string) => change((each) => left(each, key))
/** Once the file is replaced by its marked-up copy, to match the tile and its download. */
export const renameTab = (key: string, name: string) =>
  change((each) => ({
    ...each,
    files: each.files.map((tab) =>
      tab.key === key ? { ...tab, source: { ...tab.source, name } } : tab
    ),
  }))
export const copyOf = (key: string) => panel.get().copies[key]
export const keepCopy = (key: string, tile: string) =>
  change((each) => ({ ...each, copies: { ...each.copies, [key]: tile } }))
export function setWriting(key: string, writing: boolean) {
  const file = panel.get().files.find((each) => each.key === key)
  if (file && file.writing !== writing)
    change((each) => ({
      ...each,
      files: each.files.map((tab) =>
        tab.key === key ? { ...tab, writing } : tab
      ),
    }))
}
export const answer = (discard: boolean, shown: string[]) =>
  change((each) => answered(each, discard, shown))

/** A tile among `keys` with marks not yet applied (完成), checked before sending. */
export function markedTile(keys: readonly string[]): string | null {
  const file = panel
    .get()
    .files.find(
      (each) =>
        each.source.kind === "draft" &&
        keys.includes(each.source.key) &&
        unsaved(each)
    )
  return file?.key ?? null
}

/** If the selected one goes, its nearest remaining neighbour in `shown` replaces it. */
export function forgotten(
  panel: Panel,
  gone: ReadonlySet<string>,
  shown: readonly string[]
) {
  return [...gone].reduce(
    (each, key) =>
      removed(
        each,
        key,
        shown.filter((other) => other === key || !gone.has(other))
      ),
    panel
  )
}

// The file tabs in view, in order (kept by SidePanel), for finding a neighbour when a tile is sent or removed.
let inView: readonly string[] = []
export const showing = (keys: readonly string[]) => {
  inView = keys
}

/** Closes the tabs of tiles removed or sent, without asking, since the user acted. When sent, the tabs of the pictures
 * they were copies of go too, and sending from the tab in view closes the panel rather than moving to another tab. */
export function tilesGone(
  panel: Panel,
  tiles: ReadonlySet<string>,
  sent: boolean,
  shown: readonly string[]
) {
  const gone = new Set([...tiles].map((key) => `draft:${key}`))
  if (sent)
    for (const [tab, tile] of Object.entries(panel.copies))
      if (tiles.has(tile)) gone.add(tab)
  if (!panel.files.some((each) => gone.has(each.key))) return panel
  const after = forgotten(panel, gone, shown)
  return sent && gone.has(panel.tab) ? { ...after, open: false } : after
}

export function forgetTiles(keys: Iterable<string>, sent = false) {
  const current = panel.get()
  const next = tilesGone(current, new Set(keys), sent, inView)
  if (next !== current) panel.set(next)
}
