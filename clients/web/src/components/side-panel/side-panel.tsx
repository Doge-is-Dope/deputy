import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react"
import { cn } from "cn"

import {
  AttachmentView,
  type PanelPlace,
} from "@/components/side-panel/attachment-view"
import {
  CheckIcon,
  ChevronDownIcon,
  CloseIcon,
  DocumentIcon,
  MonitorIcon,
  PhotoIcon,
} from "@/components/icons"
import { Button } from "@/components/ui/button"
import { ActionDialog } from "@/components/ui/dialog"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { previewOf } from "@/lib/attachments"
import type { Connection } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { reducedMotion } from "@/lib/motion"
import {
  COMPUTER,
  answer,
  closeFile,
  showComputer,
  selectTab,
  shownFiles,
  shownTab,
  showing,
  unsaved,
  usePanel,
  type FileTab,
} from "@/lib/side-panel"

// The width of the tab row's fade (px) where tabs are out of sight.
const FADE = 32

// The narrowest panel whose bottom bar fits the markup tools plus 取消 and the add-copy button.
const ROOMY = 480

const TAB =
  "group/tab relative flex h-9 shrink-0 items-center rounded-lg transition-colors duration-150"
// A tab's selected and hover fills, matching the pressed button and the ghost button.
const fill = (selected: boolean) =>
  selected
    ? "bg-secondary"
    : "text-muted-foreground hover:bg-muted hover:text-foreground"

/** A connected computer's tab. With none connected, one tab with no id stands for the computer. */
export type ComputerTabInfo = {
  id: string | null
  name: string
  connection: Connection | null
  yours: boolean
}

/** The computer's screen with the connection dot, lit in the takeover color while the user has the desktop. */
function ComputerGlyph({
  connection,
  yours,
}: {
  connection: Connection | null
  yours: boolean
}) {
  return (
    <span className="relative size-5 shrink-0">
      <MonitorIcon
        className={cn(
          "size-5",
          // Fill the screen in the same color so it shows at a glance. The stand's lines have no inside to fill.
          yours &&
            "text-takeover-glow [fill-opacity:0.22] dark:[fill-opacity:0.3]",
          // Cut out the lines around the dot so the tab's own background shows through.
          connection &&
            "[mask-image:radial-gradient(circle_at_80%_20%,transparent_6px,black_6.5px)]"
        )}
        style={yours ? { fill: "currentColor" } : undefined}
      />
      {connection && (
        <span
          aria-hidden
          className={cn(
            "absolute top-0 right-0 size-2 rounded-full",
            connection.connected ? "bg-success" : "bg-destructive"
          )}
        />
      )}
    </span>
  )
}

function FileIcon({ file, className }: { file: FileTab; className?: string }) {
  return file.thumb || previewOf(file.source.name) === "image" ? (
    <PhotoIcon className={className} />
  ) : (
    <DocumentIcon className={className} />
  )
}

// The widest a name gets in the expanded view's button and its list.
const PICKED_NAME = 256

// How many characters at the end of a name's stem stay when the name is cut, along with its extension.
const NAME_END = 4

let ruler: CanvasRenderingContext2D | null = null

/** Fit the name into `room` by cutting its middle, keeping the end and extension so names that begin alike differ. */
function fitted(name: string, room: number, font: string) {
  ruler ??= document.createElement("canvas").getContext("2d")!
  ruler.font = font
  const width = (text: string) => ruler!.measureText(text).width
  if (width(name) <= room) return name
  const characters = Array.from(name)
  const dot = name.lastIndexOf(".")
  const stem =
    dot > 0 ? Array.from(name.slice(0, dot)).length : characters.length
  const cut = Math.max(0, stem - NAME_END)
  // The longest prefix of `from` that fits in `space`.
  const most = (from: string[], space: number) => {
    let low = 0
    let high = from.length
    while (low < high) {
      const middle = Math.ceil((low + high) / 2)
      if (width(from.slice(0, middle).join("")) <= space) low = middle
      else high = middle - 1
    }
    return from.slice(0, low).join("")
  }
  // Keep at least one character of the stem in the end, since "….png" alone can't tell files apart.
  for (let endAt = cut; endAt < stem; endAt++) {
    const end = `…${characters.slice(endAt).join("")}`
    const endWidth = width(end)
    if (endWidth <= room)
      return most(characters.slice(0, endAt), room - endWidth) + end
  }
  // If no such end fits, keep only the start.
  return `${most(characters, room - width("…"))}…`
}

/** A name fitted to its element (or `room` if the element sizes to its content), and whether it was cut. */
function useFitted(name: string, room?: number) {
  const ref = useRef<HTMLSpanElement>(null)
  const [shown, setShown] = useState(name)
  useEffect(() => {
    const element = ref.current!
    const fit = () =>
      setShown(
        fitted(
          name,
          room ?? element.clientWidth,
          getComputedStyle(element).font
        )
      )
    const observer = new ResizeObserver(fit)
    observer.observe(element)
    void document.fonts.ready.then(fit)
    return () => observer.disconnect()
  }, [name, room])
  return { ref, shown, cut: shown !== name }
}

function FileName({ name, room }: { name: string; room: number }) {
  const { ref, shown } = useFitted(name, room)
  return (
    <span ref={ref} className="overflow-hidden whitespace-nowrap">
      {shown}
    </span>
  )
}

/** A computer's tab, laid out like an attachment's. The aria-label says the connection state that the dot shows. */
function ComputerTab({
  computer: { id, name, connection, yours },
  selected,
}: {
  computer: ComputerTabInfo
  selected: boolean
}) {
  const t = useT()
  const { ref: nameRef, shown, cut } = useFitted(name)
  return (
    <Tooltip disabled={!cut}>
      <TooltipTrigger
        render={
          <button
            type="button"
            role="tab"
            aria-selected={selected}
            aria-label={
              connection ? t.tabs.computerWith(name, connection.label) : name
            }
            onClick={() =>
              id ? showComputer(undefined, id) : selectTab(COMPUTER)
            }
            className={cn(
              TAB,
              "min-w-30 grow basis-0 gap-2.5 pr-2 pl-2 text-sm font-medium",
              fill(selected)
            )}
          />
        }
      >
        <ComputerGlyph connection={connection} yours={yours} />
        <span
          ref={nameRef}
          className="min-w-0 flex-1 overflow-hidden text-left whitespace-nowrap"
        >
          {shown}
        </span>
      </TooltipTrigger>
      <TooltipContent side="bottom">{name}</TooltipContent>
    </Tooltip>
  )
}

/** An attachment's tab: an even share of the row, at least 120px (then the row scrolls). Its close button shows when
 * selected or hovered; with unsaved markup a dot replaces it until hovered. */
function FileTabButton({
  file,
  selected,
  shown,
}: {
  file: FileTab
  selected: boolean
  shown: string[]
}) {
  const t = useT()
  const { name } = file.source
  const dirty = unsaved(file)
  // Space kept at the end for the close button or the dot.
  const kept = selected || dirty
  const { ref: nameRef, shown: shownName, cut } = useFitted(name)
  return (
    <div
      data-tab={file.key}
      className={cn(
        TAB,
        "min-w-30 grow basis-0 animate-in duration-200 ease-(--ease-out) zoom-in-95 fade-in motion-reduce:zoom-in-100",
        fill(selected),
        // When its close button has keyboard focus, the tab shows its hover fill.
        !selected && "has-focus-visible:bg-muted"
      )}
    >
      <Tooltip disabled={!cut}>
        <TooltipTrigger
          render={
            <button
              type="button"
              role="tab"
              aria-selected={selected}
              aria-label={name}
              onClick={() => selectTab(file.key)}
              className={cn(
                "flex h-full min-w-0 flex-1 items-center gap-2.5 pl-2 text-sm font-medium",
                kept ? "pr-8" : "pr-2"
              )}
            />
          }
        >
          <FileIcon file={file} className="size-5 shrink-0" />
          <span
            ref={nameRef}
            className="min-w-0 flex-1 overflow-hidden text-left whitespace-nowrap"
          >
            {shownName}
          </span>
        </TooltipTrigger>
        <TooltipContent side="bottom">{name}</TooltipContent>
      </Tooltip>
      {dirty && (
        <span
          aria-hidden
          className="pointer-events-none absolute right-3 size-2 rounded-full bg-foreground/60 transition-opacity [@media(hover:hover)]:group-hover/tab:opacity-0"
        />
      )}
      <button
        type="button"
        aria-label={t.tabs.closeFile(name)}
        onClick={() => closeFile(file.key, shown)}
        className={cn(
          "absolute right-1 flex size-6 items-center justify-center rounded-xs text-muted-foreground transition-opacity hover:bg-foreground/8 hover:text-foreground focus-visible:opacity-100",
          // Shown on hover. On touch screens only the selected tab's button shows, and a hidden one ignores taps.
          selected && !dirty
            ? "opacity-100"
            : "opacity-0 [@media(hover:none)]:pointer-events-none",
          "[@media(hover:hover)]:group-hover/tab:opacity-100",
          // Drawn in the tab's hover fill, with the name fading out just before it.
          !kept &&
            "bg-muted before:pointer-events-none before:absolute before:inset-y-0 before:right-full before:w-3 before:bg-linear-to-r before:from-transparent before:to-muted hover:bg-[color-mix(in_oklch,var(--muted),var(--foreground)_8%)]"
        )}
      >
        <CloseIcon className="size-4" />
      </button>
    </div>
  )
}

/** Replaces the tabs while the panel fills the page: the selected tab's button, which lists all tabs. */
function TabPicker({
  files,
  tab,
  computers,
  shown,
}: {
  files: FileTab[]
  tab: string
  computers: ComputerTabInfo[]
  shown: ComputerTabInfo
}) {
  const t = useT()
  const chosen = files.find((each) => each.key === tab)
  // The button grows with the name up to this width, the same as the name's width in the list.
  const {
    ref: nameRef,
    shown: shownName,
    cut,
  } = useFitted(chosen?.source.name ?? shown.name, PICKED_NAME)
  const check = (key: string) =>
    key === tab && <CheckIcon className="ml-auto" />
  return (
    <Tooltip disabled={!cut}>
      <DropdownMenu>
        <TooltipTrigger
          render={
            <DropdownMenuTrigger
              render={
                <Button
                  variant="ghost"
                  aria-label={t.tabs.title}
                  className="touch-target absolute top-1.5 left-2.5 z-10 gap-1 pr-2.5 pl-2 md:top-2 md:left-2"
                />
              }
            />
          }
        >
          {chosen ? (
            <FileIcon file={chosen} className="size-5" />
          ) : (
            <ComputerGlyph connection={shown.connection} yours={shown.yours} />
          )}
          <span ref={nameRef} className="ml-1.5 whitespace-nowrap">
            {shownName}
          </span>
          <ChevronDownIcon className="size-4 text-muted-foreground" />
        </TooltipTrigger>
        <DropdownMenuContent align="start" className="max-w-80">
          {computers.map((computer) => (
            <DropdownMenuItem
              key={computer.id ?? COMPUTER}
              onClick={() =>
                computer.id
                  ? showComputer(undefined, computer.id)
                  : selectTab(COMPUTER)
              }
            >
              <MonitorIcon />
              {computer.name}
              {tab === COMPUTER && computer.id === shown.id && (
                <CheckIcon className="ml-auto" />
              )}
            </DropdownMenuItem>
          ))}
          {files.map((file) => (
            <DropdownMenuItem
              key={file.key}
              onClick={() => selectTab(file.key)}
            >
              <FileIcon file={file} />
              <FileName name={file.source.name} room={PICKED_NAME} />
              {check(file.key)}
            </DropdownMenuItem>
          ))}
        </DropdownMenuContent>
      </DropdownMenu>
      {chosen && (
        <TooltipContent side="bottom" align="start">
          {chosen.source.name}
        </TooltipContent>
      )}
    </Tooltip>
  )
}

/** Scrolls sideways, without a scrollbar, once even the narrowest tabs don't fit; a side with hidden tabs fades. */
function FileTabs({
  files,
  tab,
  children,
}: {
  files: FileTab[]
  tab: string
  children: ReactNode // the computers' tabs, before the attachments'
}) {
  const row = useRef<HTMLDivElement>(null)
  const [edges, setEdges] = useState({ start: false, end: false })
  const keys = files.map((each) => each.key)
  const measure = () => {
    const element = row.current
    if (!element) return
    const start = element.scrollLeft > 1
    const end =
      element.scrollLeft + element.clientWidth < element.scrollWidth - 1
    setEdges((was) =>
      was.start === start && was.end === end ? was : { start, end }
    )
  }
  useLayoutEffect(() => {
    const element = row.current
    if (!element) return
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  })
  // Let a mouse wheel scroll it too, since only a trackpad scrolls sideways. Not passive, so the page doesn't scroll.
  useEffect(() => {
    const element = row.current!
    const wheel = (event: WheelEvent) => {
      const sideways = Math.abs(event.deltaX) >= Math.abs(event.deltaY)
      const overflows = element.scrollWidth > element.clientWidth
      if (sideways || !overflows) return
      event.preventDefault()
      // Pixels per wheel unit. Some wheels count in lines of about 16 pixels.
      const step = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? 16 : 1
      element.scrollLeft += event.deltaY * step
    }
    element.addEventListener("wheel", wheel, { passive: false })
    return () => element.removeEventListener("wheel", wheel)
  }, [])
  // Scroll only the row: while the panel slides in, scrollIntoView would shove the whole page aside. The tab ends up
  // clear of the 32px fades.
  useEffect(() => {
    const element = row.current
    const chosen = element?.querySelector(`[data-tab="${CSS.escape(tab)}"]`)
    if (!element || !chosen) return
    const bounds = element.getBoundingClientRect()
    const place = chosen.getBoundingClientRect()
    const by =
      place.left < bounds.left + FADE
        ? place.left - bounds.left - FADE
        : place.right > bounds.right - FADE
          ? place.right - bounds.right + FADE
          : 0
    if (by)
      element.scrollBy({
        left: by,
        behavior: reducedMotion() ? "auto" : "smooth",
      })
  }, [tab, files.length])
  const fade = (on: boolean) =>
    on ? `transparent, black ${FADE}px` : "black, black"
  return (
    <div
      ref={row}
      onScroll={measure}
      className="flex min-w-0 flex-1 [scrollbar-width:none] items-center gap-1 overflow-x-auto [&::-webkit-scrollbar]:hidden"
      style={{
        maskImage:
          edges.start || edges.end
            ? `linear-gradient(to right, ${fade(edges.start)}), linear-gradient(to left, ${fade(edges.end)})`
            : undefined,
        maskComposite: "intersect",
      }}
    >
      {children}
      {files.map((each) => (
        <FileTabButton
          key={each.key}
          file={each}
          selected={each.key === tab}
          shown={keys}
        />
      ))}
    </div>
  )
}

/** The panel beside the conversation, with a tab per computer and attachment. The live view renders only while its
 * tab is selected, so nothing is captured unseen. */
export function SidePanel({
  computer,
  computers,
  shownComputer,
  runs,
  draft,
  place,
}: {
  computer: ReactNode // the live view, of the computer shown
  computers: ComputerTabInfo[]
  shownComputer: string | null // which of them the live view shows
  runs: readonly string[]
  draft: string
  place: PanelPlace
}) {
  const t = useT()
  const panel = usePanel()
  const files = shownFiles(panel, runs, draft)
  const tab = shownTab(panel, files, draft)
  const file = files.find((each) => each.key === tab) ?? null
  const shown = files.map((each) => each.key)
  useEffect(() => {
    showing(shown)
    return () => showing([])
  })
  // Where the bar has no room (a phone, a narrow panel), markup puts 取消 and the add-copy button in the top row.
  const root = useRef<HTMLDivElement>(null)
  const [narrow, setNarrow] = useState(false)
  useLayoutEffect(() => {
    const element = root.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) =>
      setNarrow(entry.contentRect.width < ROOMY)
    )
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const compact = place.phone || narrow
  const onComputer =
    computers.find((each) => each.id === shownComputer) ?? computers[0]
  const rowTaken = compact && file?.markup != null
  return (
    <div ref={root} className="relative size-full" role="tabpanel">
      {file ? (
        <AttachmentView
          key={file.key}
          file={file}
          draft={draft}
          place={place}
          compact={compact}
        />
      ) : (
        computer
      )}
      {/* Over the panel's top like the corner buttons, leaving them room, so the live view keeps its layout. */}
      {rowTaken ? null : place.expanded ? (
        <TabPicker
          files={files}
          tab={tab}
          computers={computers}
          shown={onComputer}
        />
      ) : (
        <div
          role="tablist"
          aria-label={t.tabs.title}
          className={cn(
            "pointer-events-none absolute inset-x-0 top-0 z-10 flex h-12 items-center gap-1 pr-(--end) pl-2.5 *:pointer-events-auto md:h-13 md:pl-2",
            "onExpand" in place.corner
              ? "[--end:--spacing(23)]"
              : "[--end:--spacing(14)]",
            // Clipped where the corner buttons start while sliding in (--slide), so tabs never pass under them.
            "[clip-path:inset(-8px_calc(var(--slide)*100%+var(--end))_-8px_-8px)]"
          )}
        >
          <FileTabs files={files} tab={tab}>
            {computers.map((each) => (
              <ComputerTab
                key={each.id ?? COMPUTER}
                computer={each}
                selected={tab === COMPUTER && each.id === onComputer.id}
              />
            ))}
          </FileTabs>
        </div>
      )}
      <ActionDialog
        open={panel.confirm !== null}
        onOpenChange={(open) => !open && answer(false, shown)}
        title={t.markup.discard.title}
        action={t.markup.discard.confirm}
        destructive
        onAction={() => answer(true, shown)}
      >
        <p className="text-muted-foreground">{t.markup.discard.body}</p>
      </ActionDialog>
    </div>
  )
}
