import {
  Fragment,
  type ReactNode,
  useContext,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
} from "react"
import { cn } from "cn"

import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useNow } from "@/hooks/use-now"
import { type AgentUsage, type Cost } from "@/lib/api"
import { type Shown } from "@/lib/attachments"
import {
  agentName,
  formatCost,
  formatDateTime,
  formatDollars,
  formatDuration,
  formatNumber,
  timeAgo,
} from "@/lib/format"
import { useT } from "@/lib/i18n"
import type { Remembered } from "@/lib/memory"
import { reducedMotion } from "@/lib/motion"
import { cut, FADE_MS, kept, Pace, STEP_MS } from "@/lib/reveal"
import {
  ChevronDownIcon,
  EllipsisIcon,
  InfoIcon,
  MemoryIcon,
  ProviderIcon,
} from "@/components/icons"
import { MessageAttachments } from "@/components/attachments"
import { CopyButton } from "@/components/copy-button"
import { CitedMemoriesDialog } from "@/components/memory/lines"
import { Markdown } from "@/components/markdown/markdown"
import { ComputerIcon } from "@/components/computer-icon"
import { ComputerNames, findNames, pieces } from "@/lib/mentions"

// Shown on hover, focus or an open menu, and always on touch screens. Tooltips open below, away from the message.
const ON_HOVER =
  "transition-opacity duration-150 motion-reduce:transition-none [@media(hover:hover)]:opacity-0 group-hover/message:opacity-100 group-has-[:focus-visible]/message:opacity-100 group-has-[[data-popup-open]]/message:opacity-100"

/** Marks each mentioned computer by its icon. Known ids match only those computers (a name may start a longer one);
 * otherwise any saved one after an @ does. */
function Mentioned({ text, ids }: { text: string; ids?: string[] }) {
  const saved = useContext(ComputerNames)
  const computers = ids ? saved.filter((each) => ids.includes(each.id)) : saved
  const named = findNames(
    text,
    computers.map((each) => each.name)
  )
  return pieces(text, named).map((piece, index) => {
    const id = computers.find((each) => each.name === piece.name)?.id
    if (id === undefined) return piece.text
    return (
      // The @ stays in the text for copying and screen readers.
      <span
        key={index}
        className="inline-flex items-baseline gap-1.5 font-medium"
      >
        <ComputerIcon id={id} className="self-center" />
        <span className="sr-only">@</span>
        {piece.name}
      </span>
    )
  })
}

export function UserMessage({
  text,
  time,
  sentHere = false,
  run,
  attachments = [],
  computers,
}: {
  text: string
  time?: number // unknown while it still waits to be read
  sentHere?: boolean
  run?: string // the run `attachments` belong to
  attachments?: Shown[]
  computers?: string[] // ids of mentioned computers; unknown until the log has them
}) {
  return (
    <div
      className={cn(
        "group/message flex flex-col items-end gap-1",
        !sentHere && "arrive"
      )}
    >
      {run && attachments.length > 0 && (
        <MessageAttachments run={run} attachments={attachments} />
      )}
      <div
        data-send-bubble={sentHere || undefined}
        className="max-w-[85%] rounded-3xl bg-bubble px-4 py-2.5 text-sm leading-6 whitespace-pre-wrap data-sending:pointer-events-none data-sending:relative data-sending:z-10 data-sending:bg-transparent"
      >
        <Folded>
          <Mentioned text={text} ids={computers} />
        </Folded>
      </div>
      {/* Mirrors a reply's action row, since the message sits on the other side. */}
      <MessageActions
        text={text}
        time={time}
        className="flex-row-reverse group-has-[[data-sending]]/message:invisible group-has-[[data-sending]]/message:opacity-0 group-has-[[data-sending]]/message:transition-none"
      />
    </div>
  )
}

/** A long message shows its first lines, fading out, until the user opens it. */
function Folded({ children }: { children: ReactNode }) {
  const t = useT()
  const ref = useRef<HTMLDivElement>(null)
  const [long, setLong] = useState(false)
  const [open, setOpen] = useState(false)
  // Measured again whenever its box changes, such as once the message is laid out or the page is resized.
  useLayoutEffect(() => {
    const shown = ref.current
    if (!shown || open) return
    const measure = () => setLong(shown.scrollHeight > shown.clientHeight)
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(shown)
    return () => observer.disconnect()
  }, [children, open])
  return (
    <>
      <div
        ref={ref}
        className={cn(
          !open && "max-h-72 overflow-hidden",
          !open && long && "mask-b-from-50%"
        )}
      >
        {children}
      </div>
      {long && (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="mt-1 flex items-center gap-1 text-muted-foreground transition-colors hover:text-foreground"
        >
          {open ? t.run.showLess : t.run.showMore}
          <ChevronDownIcon
            className={cn("size-4 transition-transform", open && "rotate-180")}
          />
        </button>
      )}
    </>
  )
}

/** The details menu on a run's last reply. */
type About = {
  cost: Cost | null
  agents: (AgentUsage & { name: string })[]
  took?: number // seconds, from the user's message to the end of the run
  cited: Remembered[] // the rules handed to its tasks (citedMemories)
}

/** Buttons and time under a message. They appear on hover, but the latest reply's buttons stay. */
function MessageActions({
  text,
  time,
  about,
  pinned = false,
  className,
}: {
  text?: string
  time?: number
  about?: About
  pinned?: boolean
  className?: string
}) {
  return (
    <div
      className={cn(
        "flex min-h-7 text-xs text-muted-foreground",
        !pinned && ON_HOVER
      )}
    >
      {text && (
        // Fades in once the reply's text is complete, instead of popping up under it.
        <span
          className={cn(
            "flex flex-wrap items-center gap-x-1.5 gap-y-2 transition-opacity duration-250 motion-reduce:transition-none in-data-settled:starting:opacity-0",
            className
          )}
        >
          <CopyButton text={text} />
          {about && <ReplyMore about={about} />}
          {time !== undefined && (
            <span className={cn("flex", pinned && ON_HOVER)}>
              <TimeAgo time={time} />
            </span>
          )}
        </span>
      )}
    </div>
  )
}

/** The run's duration and cost. Each agent's tokens and cost, and the rules it cited, open in their own dialogs. */
function ReplyMore({ about }: { about: About }) {
  const t = useT()
  const words = t.run.about
  // Outside the menu, since the menu closes when a dialog opens.
  const [opened, setOpened] = useState<"details" | "cited" | null>(null)
  const close = (open: boolean) => !open && setOpened(null)
  const lines: [string, string][] = []
  if (about.took !== undefined)
    lines.push([words.took, formatDuration(about.took)])
  lines.push([words.cost, about.cost ? formatCost(about.cost) : words.unknown])
  return (
    <>
      <DropdownMenu>
        <Tooltip>
          <TooltipTrigger
            render={
              <DropdownMenuTrigger
                render={
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    aria-label={t.run.usage}
                    className="touch-target text-muted-foreground [--touch-w:2.125rem] data-popup-open:bg-muted"
                  />
                }
              />
            }
          >
            <EllipsisIcon className="size-4" />
          </TooltipTrigger>
          <TooltipContent side="bottom">{t.run.usage}</TooltipContent>
        </Tooltip>
        <DropdownMenuContent align="start" className="min-w-44 text-xs">
          <div className="px-2 py-0.5">
            {lines.map(([label, value]) => (
              <div
                key={label}
                className="flex items-center justify-between gap-4 py-0.5"
              >
                <span className="text-muted-foreground">{label}</span>
                <span className="tabular-nums">{value}</span>
              </div>
            ))}
          </div>
          {(about.agents.length > 0 || about.cited.length > 0) && (
            <DropdownMenuSeparator />
          )}
          {about.agents.length > 0 && (
            <DropdownMenuItem
              onClick={() => setOpened("details")}
              className="py-1 pr-2 text-xs text-muted-foreground"
            >
              <InfoIcon className="size-3.5!" />
              {words.details}
            </DropdownMenuItem>
          )}
          {about.cited.length > 0 && (
            <DropdownMenuItem
              onClick={() => setOpened("cited")}
              className="py-1 pr-2 text-xs text-muted-foreground"
            >
              <MemoryIcon className="size-3.5!" />
              {t.run.memory.citations(about.cited.length)}
            </DropdownMenuItem>
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      <UsageDialog
        cost={about.cost}
        agents={about.agents}
        open={opened === "details"}
        onOpenChange={close}
      />
      <CitedMemoriesDialog
        memories={about.cited}
        open={opened === "cited"}
        onOpenChange={close}
      />
    </>
  )
}

// A usage dialog row or agent group. Its highlight is 8px in with a 12px radius, like the close button, so both are
// concentric with the dialog's corners.
const ROW = "col-span-full -mx-2 grid grid-cols-subgrid rounded-lg px-2"

/** Each agent's model and tokens split by price (cache reads and writes apart, unused kinds left out), main agent
 * first. Hovering an agent's row highlights its whole group, since its cost covers all of them. */
function UsageDialog({
  cost,
  agents,
  open,
  onOpenChange,
}: {
  cost: Cost | null
  agents: About["agents"]
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  const t = useT()
  const words = t.run.about
  const groups = agents.map((each) => {
    const { usage, cost: spent } = each
    const kinds: [string, number, number | undefined][] = [
      [
        words.input,
        usage.input - usage.cached - usage.cache_write,
        spent?.input,
      ],
      [words.cached, usage.cached, spent?.cached],
      [words.cacheWrite, usage.cache_write, spent?.cache_write],
      [words.output, usage.output, spent?.output],
      [words.searches, usage.searches ?? 0, spent?.search],
    ]
    return {
      agent: each.agent,
      model: each.model,
      name: each.name,
      cost: spent ? formatCost(spent) : words.unknown,
      kinds: kinds.filter(([, tokens]) => tokens > 0),
    }
  })
  const several = groups.length > 1
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* The last row's highlight is 8px from the bottom, and its text 14px, matching the sides and the title. */}
      <DialogContent className="flex max-h-[min(36rem,calc(100dvh-2rem))] flex-col pt-2.5 pb-2 sm:max-w-md">
        <DialogTitle className="flex h-8 items-center pr-8">
          {words.details}
        </DialogTitle>
        <div className="-mx-4 min-h-0 scroll-fade overflow-y-auto px-4">
          <div className="grid grid-cols-[1fr_auto_auto] gap-x-4">
            {several && (
              <div className={ROW}>
                <span className="col-span-2 py-1.5 font-medium">
                  {words.total}
                </span>
                <span className="py-1.5 text-right font-medium tabular-nums">
                  {cost ? formatCost(cost) : words.unknown}
                </span>
              </div>
            )}
            {groups.map((group, index) => (
              <Fragment key={index}>
                {several && <div className="col-span-3 my-1.5 border-t" />}
                <div
                  className={cn(
                    ROW,
                    "[@media(hover:hover)]:has-[>[data-head]:hover]:bg-accent"
                  )}
                >
                  <div data-head className={ROW}>
                    <span className="col-span-2 flex min-w-0 items-center gap-2 py-1.5">
                      <ProviderIcon
                        model={group.model}
                        className="size-4 shrink-0"
                      />
                      <span className="shrink-0 font-medium">
                        {agentName(group.agent)}
                      </span>
                      <span className="truncate text-muted-foreground">
                        {group.name}
                      </span>
                    </span>
                    <span className="py-1.5 text-right font-medium tabular-nums">
                      {group.cost}
                    </span>
                  </div>
                  {group.kinds.map(([label, tokens, dollars]) => (
                    <div key={label} className={cn(ROW, "hover:bg-accent")}>
                      <span className="py-1.5 pl-6 text-muted-foreground">
                        {label}
                      </span>
                      <span className="py-1.5 text-right tabular-nums">
                        {formatNumber(tokens)}
                      </span>
                      <span className="py-1.5 text-right text-muted-foreground tabular-nums">
                        {dollars === undefined ? "" : formatDollars(dollars)}
                      </span>
                    </div>
                  ))}
                </div>
              </Fragment>
            ))}
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}

/** Paces incoming characters (lib/reveal.ts), keeping streaming markup until the last one fades in. Text being
 * written, or written here before any of it showed (`reveal`), comes from its start. */
function useRevealed(
  text: string,
  writing: boolean,
  reveal: boolean
): [string, boolean] {
  const [moving] = useState(() => !reducedMotion())
  const [start] = useState((writing || reveal) && moving ? 0 : text.length)
  const [shown, setShown] = useState(text.slice(0, start))
  const [faded, setFaded] = useState(writing || reveal ? null : text)
  const pacing = useRef<{ pace: Pace; text: string } | null>(null)
  if (!moving && shown !== text) {
    setShown(text)
    setFaded(text)
  }
  useEffect(() => {
    if (!moving) return
    const was = pacing.current
    // Text that changed under what was shown (a citation among written words) goes on from as much as was left.
    const pacer =
      was && text.startsWith(was.text.slice(0, was.pace.shown))
        ? was
        : {
            pace: new Pace(was ? kept(was.text, was.pace.shown, text) : start),
            text,
          }
    pacer.text = text
    pacing.current = pacer
    // Step now, since more text came, then every STEP_MS while there is more.
    let frame = 0
    let timer = 0
    const step = () => {
      const count = pacer.pace.step(text.length, performance.now(), !writing)
      if (!frame)
        frame = requestAnimationFrame(() => {
          frame = 0
          setShown(text.slice(0, cut(text, pacer.pace.shown)))
        })
      if (count < text.length) timer = window.setTimeout(step, STEP_MS)
    }
    step()
    return () => {
      clearTimeout(timer)
      cancelAnimationFrame(frame)
    }
  }, [text, moving, writing, start])
  const done = !writing && shown === text
  useEffect(() => {
    if (!done || faded === text) return
    const timer = setTimeout(() => setFaded(text), FADE_MS)
    return () => clearTimeout(timer)
  }, [done, faded, text])
  return [shown, !done || faded !== text]
}

/** A reply, or commentary seen while written. The streamed key is kept, so the reveal continues without a second
 * entrance and the row keeps its height. */
export function Reply({
  text,
  time,
  about,
  pinned = false,
  writing = false,
  reveal = false,
  rise = true,
  actions = true,
}: {
  text: string
  time?: number
  about?: About
  pinned?: boolean // the conversation's last reply, whose buttons stay
  writing?: boolean
  reveal?: boolean // written here before its words showed, as when the log came with them: they come in as written
  rise?: boolean
  actions?: boolean // copy button, time and details; not under commentary
}) {
  const [shown, coming] = useRevealed(text, writing, reveal)
  const streaming = writing || shown !== text
  return (
    <div
      aria-busy={streaming || undefined}
      className={cn("group/message space-y-1", !writing && rise && "arrive")}
    >
      <Markdown text={shown} streaming={coming} className="text-sm leading-6" />
      {actions && !writing && (
        <MessageActions
          text={streaming ? undefined : text}
          time={time}
          about={about}
          pinned={pinned}
          // The button's background overhangs the text, so its icon sits near the text's edge.
          className="-ms-1.5"
        />
      )}
    </div>
  )
}

/** The thinking indicator, in a row that folds and stays mounted for the whole run. Shutting, it fades in place while
 * the fold closes from below, so the word never slides up. Text written in its place (`replaced`) replaces it at once,
 * so the two don't cross. */
export function ThinkingRow({
  shown,
  replaced = false,
  compacting = false,
}: {
  shown: boolean
  replaced?: boolean
  compacting?: boolean
}) {
  const t = useT()
  const swapped = !shown && replaced
  // Overlay scrollbars flash on every resize, so they hide while the row folds (index.css).
  const [moving, setMoving] = useState(false)
  const [was, setWas] = useState(shown)
  if (shown !== was) {
    setWas(shown)
    setMoving(!swapped)
  }
  return (
    <div
      inert={!shown}
      data-gone={shown ? undefined : ""}
      data-swapped={swapped || undefined}
      data-moving={moving || undefined}
      onTransitionEnd={(event) => {
        if (event.target === event.currentTarget) setMoving(false)
      }}
      className="group/thinking -mt-6 grid grid-rows-[1fr] transition-[grid-template-rows,opacity,filter] duration-300 ease-(--ease-out) data-gone:grid-rows-[0fr] data-gone:opacity-0 data-gone:blur-[2px] data-swapped:transition-none motion-reduce:transition-none in-data-settled:starting:grid-rows-[0fr] in-data-settled:starting:opacity-0 in-data-settled:starting:blur-[2px]"
    >
      {/* Empty once shut, so its endless animations don't draw every frame. */}
      <div className="min-h-0 overflow-hidden">
        {(shown || moving) && (
          <div className="flex items-center gap-2 pt-6 text-sm leading-6 text-muted-foreground">
            <span aria-hidden className="thinking-wave">
              <span />
              <span />
              <span />
            </span>
            <span className="shimmer">
              {compacting ? t.run.compacting : t.run.thinking}
            </span>
          </div>
        )}
      </div>
    </div>
  )
}

/** What the main agent said along the way, in place, without a reply's actions. */
export function Commentary({ text }: { text: string }) {
  return <Markdown text={text} className="arrive text-sm leading-6" />
}

/** A live relative time, with the full date and time in its tooltip. */
function TimeAgo({ time }: { time: number }) {
  const now = useNow(true, 30_000)
  return (
    <Tooltip>
      <TooltipTrigger
        render={<time dateTime={new Date(time * 1000).toISOString()} />}
      >
        {timeAgo(time, now)}
      </TooltipTrigger>
      <TooltipContent side="bottom">{formatDateTime(time)}</TooltipContent>
    </Tooltip>
  )
}
