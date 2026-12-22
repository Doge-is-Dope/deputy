import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from "react"
import { cn } from "cn"

import {
  fadeSentMessage,
  moveSentMessage,
  type SentMessage,
} from "@/components/conversation/message-send"
import { PlanSteps } from "@/components/conversation/plan-steps"
import { RunThread, TurnSkeleton } from "@/components/conversation/run-thread"
import { useMarkdownReady } from "@/components/markdown/markdown"
import { ScreenshotViewer } from "@/components/screenshot-viewer"
import { buttonVariants } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { HISTORY_PAGE, historyStart } from "@/lib/history"
import { useSessionEvents, type StreamPhase } from "@/hooks/use-run-events"
import { useLiquidGlass } from "@/hooks/use-liquid-glass"
import { usePresence } from "@/hooks/use-presence"
import { useThread } from "@/hooks/use-thread"
import { approvalFor, runningOf, type Pending, type Status } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { SIZE as GLASS } from "@/lib/liquid-glass"
import { reducedMotion } from "@/lib/motion"
import { openQuestion, samePlan, unlogged, type Plan } from "@/lib/thread"
import { ArrowDownIcon } from "@/components/icons"

// The plan card's width (w-72), its gap to the window edge (md:right-2; docking needs more than md) and to the
// conversation. Below PLAN_DOCKED the card opens over the conversation from the header instead.
const PLAN_SPACE = 288 + 8 + 12
const PLAN_DOCKED = PLAN_SPACE + 600

// Whether the run being read has a plan, whether it docks, and how many new plans were written while open here.
export type PlanReport = { has: boolean; docked: boolean; written: number }

// Within this many pixels of the end, the view follows new events.
const STICK_PX = 80
// The run being read crosses this line (a fraction of the view's height). It is rechecked once scrolling pauses, so
// scrolling past a run doesn't flash its plan.
const READING_LINE = 0.3
const READ_AFTER_MS = 150
// A sent message is placed this far below the view's top, like the first message (pt-4).
const PLACED_PX = 16
// Where each conversation was left: its first loaded turn, and the turn at the view's top with the offset into it
// (null at the end). Kept in memory for the last LEFT_AT_MAX.
const LEFT_AT = new Map<
  string,
  { first: string; at: { run: string; into: number } | null }
>()
const LEFT_AT_MAX = 50

const below = (element: HTMLElement) =>
  element.scrollHeight - element.scrollTop - element.clientHeight
const atEnd = (element: HTMLElement) => below(element) < STICK_PX
// Empty space under a placed message. Scrolling to it isn't reaching the content's end.
const roomLeft = (
  placed: RefObject<HTMLElement | null>,
  room: RefObject<HTMLElement | null>
) => (placed.current ? (room.current?.offsetHeight ?? 0) : 0)

/** Whether scrollbars float over the content and take no room, as they do on macOS with a trackpad. */
function overlayScrollbars() {
  const probe = document.createElement("div")
  probe.style.cssText =
    "position:absolute;visibility:hidden;width:50px;height:50px;overflow:scroll"
  document.body.append(probe)
  const overlay = probe.offsetWidth === probe.clientWidth
  probe.remove()
  return overlay
}

/** What the composer needs from the open question: the typed answer it expects, and the answer Enter takes. */
export type AskedQuestion = {
  suggestion: string
  recommended: string | null
  multiple: boolean
}

type TurnActions = {
  onEnded: () => void
  onOpenLive: () => void // from the current step's screenshot
  onReply: (text: string) => Promise<boolean>
  onAsked: (question: AskedQuestion | null) => void
}

const NO_LOGS: readonly string[] = []
// Shared, so turns without steering messages don't re-render on a new empty array.
const NO_MESSAGES: Pending[] = []

/** Where a run's stream stands, and whether any of it has arrived to show. */
type TurnStream = { phase: StreamPhase; shown: boolean }

/** One run of a conversation: its goal, its steps and its answer, streamed while it runs. */
function RunTurn({
  run,
  logs,
  goal,
  going,
  started,
  status,
  latest,
  nextAnswer,
  answersQuestion,
  visible,
  takingOver,
  steering,
  sentMessage,
  wake,
  onStream,
  onPlan,
  ...actions
}: TurnActions & {
  run: string // the session's first turn, used as its id
  logs: readonly string[] // its turns' and tasks' logs, from the conversation's list
  goal: string | null // what the user sent, from the list or from this page
  going: boolean // the conversation's list says it has not ended
  started: boolean // started from this page just now
  status: Status | null
  latest: boolean
  nextAnswer: string | null // what began the next run, if it answers the question this one left open
  answersQuestion: boolean
  onTimes: (run: string, asked: number | null, sent: number | null) => void
  visible: boolean
  takingOver: boolean // the composer asks the user to take over the desktop for this run
  steering: Pending[] // steering messages for this session, until its log has them
  sentMessage?: string | null
  wake: number // changes when the runtime is reachable again, so a stream waiting to reconnect retries at once
  onStream: (run: string, stream: TurnStream) => void
  onPlan: (run: string, plan: Plan | null, active: boolean) => void
}) {
  const session = runningOf(status, { run })
  const active = session !== null
  // Task logs its turns name before the list or the status has them.
  const [named, setNamed] = useState<readonly string[]>(NO_LOGS)
  const known = [
    ...new Set([
      run,
      ...logs,
      ...(session?.turn ? [session.turn] : []),
      ...(session?.tasks ?? []),
      ...named,
    ]),
  ].sort()
  const { events, phase, done, draft, final, search, streamed } =
    useSessionEvents(known, !active, actions.onEnded, wake)
  const recorded = events.flatMap((event) =>
    event.type === "task" && event.record && !known.includes(event.record)
      ? [event.record]
      : []
  )
  // Streamed from the next render. Known ones are filtered out above, so this doesn't loop.
  if (recorded.length) setNamed([...new Set([...named, ...recorded])])
  // What the user sent, shown before the log for a run that is working, just started here, or unreadable for now.
  // A finished run's log arrives at once, so it waits for that.
  const early =
    goal !== null &&
    (active ||
      started ||
      phase === "retrying" ||
      (going && events.length === 0))
      ? goal
      : null
  const shown = events.length > 0 || early !== null
  useEffect(
    () => onStream(run, { phase, shown }),
    [run, phase, shown, onStream]
  )
  const thread = useThread(events)
  // Report its plan only once the log has come. Before that, a null plan would wrongly say it has none.
  const logged = events.length > 0
  useEffect(() => {
    if (logged) onPlan(run, thread.plan, active)
  }, [run, thread.plan, active, logged, onPlan])
  const open =
    unlogged(thread, steering).length === 0 ? openQuestion(thread) : undefined
  const suggestion = open?.suggestion ?? null
  const multiple = open?.multiple ?? false
  const recommended = multiple ? null : (open?.options[0]?.label ?? null)
  const askedAt = openQuestion(thread)?.time ?? null
  const { onAsked, onTimes } = actions
  useEffect(
    () => onTimes(run, askedAt, thread.sent),
    [run, askedAt, thread.sent, onTimes]
  )
  useEffect(() => {
    if (latest)
      onAsked(
        suggestion === null ? null : { suggestion, recommended, multiple }
      )
  }, [latest, suggestion, recommended, multiple, onAsked])
  const [shot, setShot] = useState<number | null>(null)

  // An earlier turn loaded while scrolling up shows once some of it arrives. One whose load fails keeps its skeleton.
  if (visible && !latest && !shown && phase !== "retrying") return null

  return (
    <>
      <RunThread
        run={run}
        thread={thread}
        sent={early}
        dropped={phase === "retrying"}
        latest={latest}
        visible={visible}
        // A run the runtime doesn't have has nothing more to come either.
        loaded={done || phase === "missing"}
        active={active}
        error={status?.error?.run === run ? status.error.message : null}
        desktops={status?.desktops}
        models={status?.models}
        approving={approvalFor(status, known)?.consequence ?? null}
        takingOver={takingOver}
        steering={steering}
        sentMessage={sentMessage}
        draft={draft}
        answering={final}
        search={search}
        streamed={streamed}
        onOpenShot={(step) =>
          setShot(thread.screenshots.findIndex((each) => each.key === step))
        }
        onOpenLive={actions.onOpenLive}
        onReply={actions.onReply}
        nextAnswer={nextAnswer}
        answersQuestion={answersQuestion}
      />
      <ScreenshotViewer
        run={run}
        shots={thread.screenshots}
        index={shot}
        onIndexChange={setShot}
      />
    </>
  )
}

/** Stream the conversation's runs in order; follow new events only while at the bottom. */
export function RunView({
  thread,
  runs,
  logs,
  goals,
  going,
  started,
  sentMessage,
  listed,
  status,
  asking = null,
  steering = null,
  offline,
  composer,
  planShown,
  onPlan,
  onClosePlan,
  onEnded,
  onOpenLive,
  onReply,
  onAsked,
}: TurnActions & {
  thread: string
  runs: string[] // oldest first: each session's first turn
  logs: ReadonlyMap<string, readonly string[]> // each session's logs, by its first turn
  goals: ReadonlyMap<string, string> // what the user sent each run, where known so far
  going: ReadonlySet<string> // runs the list says have not ended
  started: string | null // the run most recently started from this page
  sentMessage: SentMessage | null
  listed: boolean // the run list has loaded (or failed), so `runs` is complete
  status: Status | null
  asking?: string | null // the run the composer asks the user to take over the desktop for
  steering?: { run: string; messages: Pending[] } | null // steering messages sent to the session in progress
  offline: boolean
  composer: ReactNode
  planShown: boolean // the header shows the plan: beside the conversation, or opened over it
  onPlan: (plan: PlanReport) => void
  onClosePlan: () => void // on a press elsewhere or Escape
}) {
  const t = useT()
  const [first, setFirst] = useState<string | null>(
    () => LEFT_AT.get(thread)?.first ?? null
  )
  const start = historyStart(runs, first)
  if (listed && runs.length > 0 && !runs.includes(first ?? ""))
    setFirst(runs[start])
  // Before the list arrives, show the runs already known (mostly one just started), so their events load meanwhile.
  const shownRuns = listed ? runs.slice(start) : runs
  const anchor = useRef<{ element: Element; top: number } | null>(null)
  const earlier = useRef<HTMLDivElement>(null)
  // Each run's stream state, as its turn reports it.
  const [streams, setStreams] = useState<Record<string, TurnStream>>({})
  const onStream = useCallback(
    (run: string, stream: TurnStream) =>
      setStreams((current) =>
        current[run]?.phase === stream.phase &&
        current[run]?.shown === stream.shown
          ? current
          : { ...current, [run]: stream }
      ),
    []
  )
  const states = shownRuns.map((run) => streams[run])
  // Keep the anchor until earlier runs finish replaying, not just until their first event.
  const loadingEarlier = states
    .slice(0, -1)
    .some(
      (stream) =>
        !stream || stream.phase === "connecting" || stream.phase === "open"
    )
  // Only the loaded turns are known, so the conversation is missing when none of them exists.
  const missing =
    states.length > 0 && states.every((stream) => stream?.phase === "missing")
  const shown = states.some((stream) => stream?.shown)
  const retrying = states.some((stream) => stream?.phase === "retrying")
  const placeholder = missing ? "missing" : retrying && !shown ? "failed" : null
  // Revealed once all runs load, so an earlier turn never shows alone; a run just started here shows at once.
  const [ready, setReady] = useState(
    () => runs.length === 1 && runs[0] === started
  )
  const markdownReady = useMarkdownReady()
  if (
    !ready &&
    markdownReady &&
    listed &&
    states.every(
      (stream) =>
        stream &&
        stream.phase !== "connecting" &&
        (stream.phase !== "open" || stream.shown)
    )
  )
    setReady(true)
  const [wake, setWake] = useState(0)
  const [wasOffline, setWasOffline] = useState(offline)
  if (wasOffline !== offline) {
    setWasOffline(offline)
    if (!offline) setWake((count) => count + 1)
  }
  const [plans, setPlans] = useState<
    Record<string, { plan: Plan | null; active: boolean }>
  >({})
  const [times, setTimes] = useState<
    Record<string, { asked: number | null; sent: number | null }>
  >({})
  const onRunTimes = useCallback(
    (run: string, asked: number | null, sent: number | null) =>
      setTimes((current) =>
        current[run]?.asked === asked && current[run]?.sent === sent
          ? current
          : { ...current, [run]: { asked, sent } }
      ),
    []
  )
  // Whether a run's opening message was sent after the previous run's question was asked, so it shows with it.
  const answers = (run: string | undefined) => {
    if (run === undefined) return false
    const asked = times[runs[runs.indexOf(run) - 1]]?.asked
    const sent = times[run]?.sent
    // Until its log arrives, a just-sent message counts as the answer, so it doesn't first show as a bubble.
    return asked != null && (sent == null || sent > asked)
  }
  const [reading, setReading] = useState<string | null>(null)
  // Unchanged plans keep their object; a new copy each frame of a reply would re-render everything.
  const onRunPlan = useCallback(
    (run: string, plan: Plan | null, active: boolean) =>
      setPlans((current) =>
        current[run] &&
        samePlan(current[run].plan, plan) &&
        current[run].active === active
          ? current
          : { ...current, [run]: { plan, active } }
      ),
    []
  )
  // The plan of the run being read. A run that wrote none, or an empty one, has none.
  const current = reading ? plans[reading] : undefined
  const hasPlan = (current?.plan?.steps.length ?? 0) > 0
  // If any run has a plan, the space beside the conversation stays reserved, so the text doesn't reflow.
  const newest = shownRuns.findLast(
    (run) => (plans[run]?.plan?.steps.length ?? 0) > 0
  )
  const written = newest !== undefined
  // New plans written while open here: from an active run, sharing no step with the previous plan.
  const names = newest ? plans[newest].plan!.steps.map((s) => s.content) : []
  const [planNames, setPlanNames] = useState<string[]>([])
  const [newPlans, setNewPlans] = useState(0)
  if (names.join("\n") !== planNames.join("\n")) {
    setPlanNames(names)
    if (plans[newest!]?.active && !names.some((n) => planNames.includes(n)))
      setNewPlans(newPlans + 1)
  }
  // The plan the card shows, kept during its exit once the run being read has none.
  const [kept, setKept] = useState<{
    run: string
    plan: Plan
    active: boolean
  } | null>(null)
  if (
    hasPlan &&
    (kept?.run !== reading ||
      kept.plan !== current!.plan ||
      kept.active !== current!.active)
  )
    setKept({ run: reading!, plan: current!.plan!, active: current!.active })
  const frame = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useLayoutEffect(() => {
    const element = frame.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) =>
      setWidth(entry.contentRect.width)
    )
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const docked = width >= PLAN_DOCKED
  // Wait for the run being read to report its plan, so switching between conversations doesn't flash the header button.
  const said = current !== undefined
  useEffect(() => {
    if (said) onPlan({ has: hasPlan, docked, written: newPlans })
  }, [said, hasPlan, docked, newPlans, onPlan])
  const showPlan = hasPlan && planShown && width > 0
  const [planMounted, planClosing] = usePresence(showPlan, 250)
  const card = useRef<HTMLElement>(null)
  // Over the conversation, it closes like a menu: on a press elsewhere, or Escape.
  useEffect(() => {
    if (!showPlan || docked) return
    const press = (event: PointerEvent) => {
      const target = event.target as Element
      if (
        card.current?.contains(target) ||
        target.closest("[data-plan-toggle]")
      )
        return
      onClosePlan()
    }
    const key = (event: KeyboardEvent) =>
      event.key === "Escape" && onClosePlan()
    document.addEventListener("pointerdown", press)
    document.addEventListener("keydown", key)
    return () => {
      document.removeEventListener("pointerdown", press)
      document.removeEventListener("keydown", key)
    }
  }, [showPlan, docked, onClosePlan])
  const scroller = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const turns = useRef<HTMLDivElement>(null)
  const room = useRef<HTMLDivElement>(null)
  const dock = useRef<HTMLDivElement>(null)
  const following = useRef(true)
  const lastTop = useRef(0)
  const readLater = useRef<number | undefined>(undefined)
  // The run crossing the reading line, or the last run when at the end.
  const read = useCallback(() => {
    const element = scroller.current
    const list = turns.current
    if (!element || !list) return
    const all = [...list.children].filter((child): child is HTMLElement =>
      child.hasAttribute("data-run")
    )
    const line =
      element.getBoundingClientRect().top + element.clientHeight * READING_LINE
    const turn = atEnd(element)
      ? all.at(-1)
      : (all.findLast((each) => each.getBoundingClientRect().top <= line) ??
        all[0])
    setReading(turn?.dataset.run ?? null)
  }, [])
  useEffect(() => {
    read()
    return () => window.clearTimeout(readLater.current)
  }, [read, ready, runs, start])
  const lastHeight = useRef(0)
  const [behind, setBehind] = useState(false)
  const lens = useLiquidGlass()
  // The turn whose message is held at the view's top while its answer comes in below; the scroll target while moving
  // there; the turns already seen, so only a new one is placed; and whether the conversation has been shown.
  const placed = useRef<HTMLElement | null>(null)
  const placing = useRef<number | null>(null)
  const seen = useRef(new WeakSet<Element>())
  const opened = useRef(false)
  // The bubble flying from the composer, and the layout effect below, which can hand its scroll to it.
  const sending = useRef<{ bubble: HTMLElement; stop: () => void } | null>(null)
  const layoutScroll = useRef<
    ((move?: HTMLElement) => (() => number) | null) | null
  >(null)
  // The observer below reads these as of the last render.
  const working = runs.some((run) => runningOf(status, { run }) !== null)
  const latestWorking =
    runs.length > 0 && runningOf(status, { run: runs.at(-1)! }) !== null
  const now = useRef({
    shown: false,
    latestWorking: false,
    answering: false,
    first: "",
  })
  useLayoutEffect(() => {
    now.current = {
      shown: ready && placeholder === null,
      latestWorking,
      // The last run answers the previous run's question, so it stays where that was asked.
      answering: times[runs.at(-2) ?? ""]?.asked != null,
      first: shownRuns[0] ?? "",
    }
  })

  const loadEarlier = useCallback(() => {
    const top = scroller.current!.getBoundingClientRect().top
    const element = [...turns.current!.children].find(
      (child) =>
        child.hasAttribute("data-run") &&
        child.getBoundingClientRect().bottom > top
    )
    anchor.current = element
      ? { element, top: element.getBoundingClientRect().top }
      : null
    following.current = false
    placed.current = null
    placing.current = null
    setFirst(runs[Math.max(0, start - HISTORY_PAGE)])
  }, [runs, start])

  useEffect(() => {
    const target = earlier.current
    if (!target || !ready || loadingEarlier) return
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) loadEarlier()
      },
      { root: scroller.current }
    )
    observer.observe(target)
    return () => observer.disconnect()
  }, [ready, loadingEarlier, loadEarlier])

  // Stay at the end while the user is there as the height changes.
  useLayoutEffect(() => {
    const element = scroller.current
    const inner = content.current
    const list = turns.current
    if (!element || !inner || !list || !dock.current) return
    // Overlay scrollbars flash on every resize, as while steps fold. They take no space, so index.css hides them
    // meanwhile.
    element.toggleAttribute("data-overlay-scrollbars", overlayScrollbars())
    const topFor = (turn: HTMLElement) =>
      turn.getBoundingClientRect().top -
      inner.getBoundingClientRect().top -
      PLACED_PX
    // Keeps the content tall enough for the placed turn to reach the view's top. A turn that is gone (a replaced
    // skeleton) is unplaced. Written only on change, so each frame of a streaming reply lays out once.
    const fit = () => {
      if (placed.current && !placed.current.isConnected) placed.current = null
      const height = placed.current
        ? `${topFor(placed.current) + element.clientHeight - dock.current!.offsetHeight}px`
        : ""
      if (inner.style.minHeight !== height) inner.style.minHeight = height
    }
    // The last turn the first time it shows, not a message sent into a working run. Turns are direct children of the
    // list (screenshots open in a portal), so only the children are checked.
    const fresh = () => {
      if (!now.current.shown) return null
      const all = list.children
      const last = all[all.length - 1] as HTMLElement | undefined
      const unseen = last?.hasAttribute("data-turn") && !seen.current.has(last)
      for (let index = 0; index < all.length; index++)
        seen.current.add(all[index])
      return unseen ? last! : null
    }
    const layout = (move?: HTMLElement) => {
      let scrollTo: (() => number) | null = null
      // Old replies can keep growing after their stream ends (markdown, images), so hold the turn in place until
      // the user moves, even without native scroll anchoring.
      const held = anchor.current
      if (held?.element.isConnected)
        element.scrollTop += held.element.getBoundingClientRect().top - held.top
      // A new turn goes to the view's top if the view was at the end, and its answer comes in below. An opened
      // conversation reopens where it was left, else at its end, or places its last turn if that run is working.
      // "At the end" uses the last scroll position, since content that shrank meanwhile may have pulled it up.
      const sent = fresh()
      if (sent) {
        const opening = !opened.current
        opened.current = true
        const at = opening ? LEFT_AT.get(thread)?.at : null
        const back =
          at &&
          [...list.children].find(
            (child) => (child as HTMLElement).dataset.run === at.run
          )
        if (at && back) {
          // The browser keeps it there as what is above it loads (overflow-anchor).
          following.current = false
          element.scrollTop +=
            back.getBoundingClientRect().top -
            element.getBoundingClientRect().top +
            at.into
        } else if (
          opening
            ? now.current.latestWorking
            : !now.current.answering &&
              (lastHeight.current - lastTop.current - element.clientHeight <
                STICK_PX ||
                placed.current?.isConnected === false)
        ) {
          placed.current = sent
          following.current = false
          fit()
          // A view already there fires no scroll event, so it isn't marked as moving.
          const top = topFor(sent)
          const smooth = !opening && !reducedMotion()
          placing.current =
            smooth && Math.abs(element.scrollTop - top) > 1 ? top : null
          if (smooth && move === sent) scrollTo = () => topFor(sent)
          else
            element.scrollTo({ top, behavior: smooth ? "smooth" : "instant" })
        }
      }
      if (placed.current) fit()
      const shrank = element.scrollHeight < lastHeight.current
      lastHeight.current = element.scrollHeight
      if (following.current) {
        if (move) scrollTo = () => element.scrollHeight - element.clientHeight
        else if (!sending.current?.bubble.hasAttribute("data-sending"))
          element.scrollTop = element.scrollHeight
      }
      // Shrunken content fires no scroll event. Only exactly nothing below counts: a view merely near the end would be
      // pulled down mid-fold, since steps the user unfolds still sit near the end in their first frames.
      else if (shrank && below(element) <= 1 && !roomLeft(placed, room))
        following.current = true
      setBehind(
        !following.current &&
          placing.current === null &&
          below(element) - roomLeft(placed, room) >= STICK_PX
      )
      return scrollTo
    }
    layoutScroll.current = layout
    const observer = new ResizeObserver(() => layout())
    observer.observe(inner)
    // The list can grow inside the space under a placed message while the content's height stays the same.
    observer.observe(list)
    observer.observe(element)
    // The composer is scrolled content, so a growing draft grows it too.
    observer.observe(dock.current)
    return () => {
      observer.disconnect()
      layoutScroll.current = null
      // Recorded while still laid out. A conversation never shown (or remounted in development) keeps the old entry.
      if (!opened.current) return
      LEFT_AT.delete(thread)
      const top = element.getBoundingClientRect().top
      const all = [...list.children].filter((child) =>
        child.hasAttribute("data-run")
      )
      const turn = all.findIndex(
        (child) => child.getBoundingClientRect().bottom > top
      )
      const end =
        following.current ||
        placing.current !== null ||
        below(element) - roomLeft(placed, room) < STICK_PX ||
        turn < 0
      LEFT_AT.set(thread, {
        first: now.current.first,
        at: end
          ? null
          : {
              run: (all[turn] as HTMLElement).dataset.run!,
              into: top - all[turn].getBoundingClientRect().top,
            },
      })
      if (LEFT_AT.size > LEFT_AT_MAX)
        LEFT_AT.delete(LEFT_AT.keys().next().value!)
    }
  }, [thread])

  useLayoutEffect(() => {
    const element = scroller.current
    const list = turns.current
    const bubble = list?.querySelector<HTMLElement>("[data-send-bubble]")
    if (!sentMessage || !element || list?.hidden || !bubble) return
    // The view scrolls where the layout would, in step with the bubble.
    const turn = bubble.closest<HTMLElement>("[data-turn]") ?? undefined
    const scrollTo = layoutScroll.current?.(turn) ?? null
    const stop = moveSentMessage(
      bubble,
      sentMessage,
      element,
      dock.current,
      scrollTo
    )
    if (stop) {
      sending.current = { bubble, stop }
      return () => {
        stop()
        sending.current = null
      }
    }
    if (scrollTo)
      element.scrollTo({
        top: scrollTo(),
        behavior: following.current ? "instant" : "smooth",
      })
    return fadeSentMessage(bubble.parentElement!)
  }, [sentMessage])

  // Releases the turn held in place while earlier ones load.
  const release = () => {
    anchor.current = null
  }
  // A wheel or swipe also lands a flying bubble, before it scrolls against the user.
  const releaseScroll = () => {
    release()
    sending.current?.stop()
  }

  function onScroll() {
    const element = scroller.current!
    const end = atEnd(element)
    const left = roomLeft(placed, room)
    // Only scrolling up stops following, not a scroll to an end the content outgrew. Following resumes only once the
    // content outgrows the empty space under a placed message.
    if (end && !left) following.current = true
    else if (element.scrollTop < lastTop.current) following.current = false
    // The move to a placed message ends when it arrives or reaches the end, or the user scrolls back.
    if (
      placing.current !== null &&
      (end ||
        element.scrollTop < lastTop.current ||
        Math.abs(element.scrollTop - placing.current) <= 1)
    )
      placing.current = null
    lastTop.current = element.scrollTop
    window.clearTimeout(readLater.current)
    readLater.current = window.setTimeout(read, READ_AFTER_MS)
    setBehind(
      !following.current &&
        placing.current === null &&
        below(element) - left >= STICK_PX
    )
  }

  return (
    <div ref={frame} className="relative flex min-h-0 flex-1 flex-col">
      <div
        ref={scroller}
        onScroll={onScroll}
        onPointerDownCapture={release}
        onKeyDownCapture={release}
        onWheelCapture={releaseScroll}
        onTouchMoveCapture={releaseScroll}
        // With the plan docked, the conversation slides to keep left of it.
        style={{
          paddingRight: docked && planShown && written ? PLAN_SPACE : 0,
        }}
        // A reserved gutter keeps content put when a space-taking scrollbar appears.
        className="flex min-h-0 flex-1 [scrollbar-gutter:stable] flex-col overflow-y-auto transition-[padding-right] duration-300 ease-(--ease-drawer) motion-reduce:transition-none"
      >
        <div
          ref={content}
          // Unfolded work opens downward in place, so stop following until the user is back at the end.
          onClickCapture={(event) => {
            if ((event.target as Element).closest("[aria-expanded]"))
              following.current = false
          }}
          // A placed message's min-height is a floor, not a box to overflow. The px-4 inside the max width makes the
          // text as wide as the home page's composer, whose px-4 is outside it.
          className="mx-auto flex w-full max-w-[calc(var(--container-3xl)+2rem)] shrink-0 grow flex-col px-4 pt-4 pb-10"
        >
          {placeholder && (
            <div className="flex flex-1 flex-col items-center justify-center gap-2 pb-[10vh] text-center">
              <p className="text-lg tracking-tight">
                {placeholder === "missing" ? t.run.notFound : t.run.loadFailed}
              </p>
              {placeholder === "missing" ? (
                <a
                  href="#"
                  className={cn(
                    buttonVariants({ variant: "outline" }),
                    "mt-3 rounded-full"
                  )}
                >
                  {t.sidebar.new}
                </a>
              ) : (
                <p className="text-sm text-muted-foreground">
                  {t.connection.offlineDetail}
                </p>
              )}
            </div>
          )}
          {!ready && placeholder === null && <TurnSkeleton long />}
          {/* Mounted during a placeholder or load so streams keep retrying. Laid out only once shown, which resizes it,
          so the view lands at the end in the frame it appears. */}
          <div
            ref={turns}
            hidden={placeholder !== null || !ready}
            className="space-y-10"
          >
            {start > 0 && (
              // Skipped off screen, so its spinner doesn't repaint the page every frame.
              <div
                ref={earlier}
                className="flex h-8 items-center justify-center [content-visibility:auto]"
              >
                <Spinner />
              </div>
            )}
            {shownRuns.map((run) => (
              <RunTurn
                key={run}
                run={run}
                logs={logs.get(run) ?? NO_LOGS}
                goal={goals.get(run) ?? null}
                going={going.has(run)}
                started={run === started}
                sentMessage={
                  run === sentMessage?.run ? sentMessage.message : undefined
                }
                status={status}
                latest={run === runs.at(-1)}
                visible={ready}
                takingOver={asking === run}
                steering={
                  steering?.run === run ? steering.messages : NO_MESSAGES
                }
                wake={wake}
                onStream={onStream}
                onPlan={onRunPlan}
                onEnded={onEnded}
                onOpenLive={onOpenLive}
                onReply={onReply}
                onAsked={onAsked}
                onTimes={onRunTimes}
                nextAnswer={
                  answers(runs[runs.indexOf(run) + 1])
                    ? (goals.get(runs[runs.indexOf(run) + 1]) ?? null)
                    : null
                }
                answersQuestion={answers(run)}
              />
            ))}
          </div>
          {/* Fills what a placed message's min-height leaves. */}
          {ready && placeholder === null && (
            <div ref={room} aria-hidden className="flex-1" />
          )}
        </div>
        {/* Sticks to the bottom over a fade, so the edge doesn't cut a line in half. Being scrolled content, the
        conversation's end still clears it, and a short conversation grows to keep it at the bottom. */}
        <div
          ref={dock}
          className="sticky bottom-0 mx-auto w-full max-w-[calc(var(--container-3xl)+2rem)] px-4 pb-4 before:pointer-events-none before:absolute before:inset-0 before:bg-linear-to-t before:from-background before:to-transparent"
        >
          {/* Scroll-to-latest glass button; while the agent works it shows the wave, and the arrow on hover. A plain
          button, since the glass is its whole surface. Once the lens map is drawn, this filter blurs and bends what is
          under the glass. */}
          {lens && (
            <svg aria-hidden width={0} height={0} className="absolute">
              <filter
                id="liquid-glass"
                x={0}
                y={0}
                width={GLASS}
                height={GLASS}
                filterUnits="userSpaceOnUse"
                primitiveUnits="userSpaceOnUse"
                colorInterpolationFilters="sRGB"
              >
                <feGaussianBlur
                  in="SourceGraphic"
                  stdDeviation={0.5}
                  edgeMode="duplicate"
                  result="soft"
                />
                <feImage
                  href={lens.map}
                  x={0}
                  y={0}
                  width={GLASS}
                  height={GLASS}
                  preserveAspectRatio="none"
                  result="map"
                />
                <feDisplacementMap
                  in="soft"
                  in2="map"
                  scale={lens.scale}
                  xChannelSelector="A"
                  yChannelSelector="R"
                />
              </filter>
            </svg>
          )}
          <button
            type="button"
            aria-label={t.run.scrollToLatest}
            aria-hidden={!behind}
            tabIndex={behind ? undefined : -1}
            data-lens={lens ? "" : undefined}
            style={
              lens
                ? ({
                    "--glass-glint": `url("${lens.glint}")`,
                    "--glass-glint-dark": `url("${lens.glintDark}")`,
                  } as CSSProperties)
                : undefined
            }
            className={cn(
              "group/latest absolute bottom-full left-1/2 mb-6 flex size-8 -translate-x-1/2 items-center justify-center rounded-full glass transition-[opacity,visibility] duration-120 outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
              !behind && "invisible opacity-0"
            )}
            onClick={() =>
              scroller.current?.scrollTo({
                top: scroller.current.scrollHeight,
                behavior: "smooth",
              })
            }
          >
            {/* The icon stays through the fade out; the button turns invisible only once faded. The wave pauses while
            hidden. */}
            {working && (
              <span
                aria-hidden
                className={cn(
                  "thinking-wave group-hover/latest:hidden group-focus-visible/latest:hidden",
                  !behind && "[--thinking-play:paused]"
                )}
              >
                <span />
                <span />
                <span />
              </span>
            )}
            <ArrowDownIcon
              className={cn(
                working &&
                  "hidden group-hover/latest:block group-focus-visible/latest:block"
              )}
            />
          </button>
          {/* Delayed a second, so a quick reconnect never flashes it. */}
          {retrying && shown && (
            <p
              role="status"
              className="mx-auto mb-2 w-fit animate-in rounded-full border bg-background px-3 py-1 text-center text-sm text-muted-foreground delay-1000 duration-200 fill-mode-both fade-in"
            >
              {t.connection.reconnecting}
            </p>
          )}
          {!missing && composer}
        </div>
      </div>
      {/* Top right, where the work never moves it. It grows from that corner a moment after the conversation starts
        making room, so it doesn't cover content still moving away. */}
      {planMounted && kept && (
        <aside
          ref={card}
          aria-label={t.run.plan}
          data-closing={planClosing || undefined}
          className={cn(
            "absolute top-2 right-2.5 z-10 flex max-h-[calc(100%-7rem)] w-72 origin-top-right flex-col overflow-y-auto rounded-2xl px-4 pt-3 pb-2.5 transition-[opacity,scale,filter] delay-100 duration-250 ease-(--ease-out) data-closing:scale-95 data-closing:opacity-0 data-closing:blur-[2px] data-closing:delay-0 motion-reduce:transition-opacity motion-reduce:data-closing:scale-100 motion-reduce:data-closing:blur-none md:right-2 starting:scale-95 starting:opacity-0 starting:blur-[2px] motion-reduce:starting:scale-100 motion-reduce:starting:blur-none",
            docked
              ? "border bg-background shadow-xs"
              : "bg-popover text-popover-foreground shadow-md ring-1 ring-foreground/10"
          )}
        >
          <p className="pb-1 text-sm text-muted-foreground">{t.run.plan}</p>
          {/* Another run's plan fades in whole, not step by step. */}
          <div
            key={kept.run}
            className="transition-opacity duration-150 ease-(--ease-out) motion-reduce:transition-none starting:opacity-0"
          >
            <PlanSteps plan={kept.plan} active={kept.active} />
          </div>
        </aside>
      )}
    </div>
  )
}
