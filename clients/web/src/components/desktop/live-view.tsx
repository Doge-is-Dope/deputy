import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type RefObject,
  type ReactNode,
} from "react"
import { cn } from "cn"

import { AnswerPair } from "@/components/composer/answers"
import { RemoteScreen } from "@/components/desktop/remote-screen"
import { CornerButton } from "@/components/side-panel/corner-button"
import {
  CheckIcon,
  CopyIcon,
  CursorEnterIcon,
  HandIcon,
  KeyboardIcon,
  MonitorIcon,
  OfflineIcon,
  PointingHandIcon,
  SpinnerIcon,
} from "@/components/icons"
import { Button } from "@/components/ui/button"
import { Spinner } from "@/components/ui/spinner"
import { useRunLog } from "@/hooks/use-run-events"
import { useCopy } from "@/hooks/use-copy"
import { NUDGE_MS, useFlash } from "@/hooks/use-flash"
import { useLive } from "@/hooks/use-live"
import { usePresence } from "@/hooks/use-presence"
import { useDoingNow } from "@/hooks/use-doing-now"
import { useTaskClock } from "@/hooks/use-task-clock"
import { useThread } from "@/hooks/use-thread"
import {
  userSince,
  type Approval,
  type Decision,
  type Owner,
  type DesktopStatus,
  type Status,
} from "@/lib/api"
import {
  formatDuration,
  problemOf,
  problemReport,
  type Problem,
} from "@/lib/format"
import {
  canDrawLiquid,
  createLiquidTakeover,
  type LiquidTakeover,
} from "@/lib/liquid-takeover"
import { useT } from "@/lib/i18n"
import { reducedMotion } from "@/lib/motion"
import { themeStyle, useAppearance } from "@/lib/appearance"
import { mergeSession } from "@/lib/logs"
import { openSettings } from "@/lib/settings"
import { runningTask, stepUnderWay, type Task } from "@/lib/thread"

// After the pill switches, its button ignores clicks this long, so a double click can't take over and hand back.
const SWITCH_LOCK_MS = 1000
// A takeover confirmed within this goes straight to the user's pill; a slower one shows that it's under way.
const TAKING_AFTER_MS = 250
const HOLD_MS = 500
// When the video arrives, the cover over the screen fades out over this time, and the pill fades in below it.
const REVEAL_MS = 200
// How long the desktop can be down before the user is asked to report it. Most problems clear within seconds.
const REPORT_AFTER_MS = 30_000

// On a control change, label and button resize together (RESIZE) on index.css's --ease-in-out (WAAPI can't read CSS
// variables). Old text blurs out fast (ROLL_OUT, on --ease-out); new text rises from a blur just behind (ROLL_IN). A
// growing label rolls in later (ROLL_IN_LATE_MS), once there is room, since nothing clips its overflow.
const EASE_OUT = "cubic-bezier(0.23, 1, 0.32, 1)"
const EASE_IN_OUT = "cubic-bezier(0.77, 0, 0.175, 1)"
const ROLL_RISE = 3
const ROLL_BLUR = "blur(4px)"
const ROLL_OUT: KeyframeAnimationOptions = {
  duration: 150,
  easing: EASE_OUT,
}
const ROLL_IN: KeyframeAnimationOptions = {
  duration: 250,
  delay: 30,
  easing: EASE_OUT,
  fill: "backwards",
}
const ROLL_IN_LATE_MS = 90
const RESIZE: KeyframeAnimationOptions = {
  duration: 300,
  easing: EASE_IN_OUT,
}

/** Classes for a text sharing a spot (data-text): the shown one sets the size, the others sit hidden on top. */
function slot(shown: boolean, place: "center" | "end") {
  return cn(
    "flex shrink-0 items-center gap-2",
    !shown && "pointer-events-none absolute opacity-0",
    !shown && (place === "center" ? "inset-0 justify-center" : "top-0 right-0")
  )
}

/** Keep both glyphs mounted so a quick request cancels the fade without flashing or changing the button's width. */
function ControlActionIcon({
  busy,
  children,
}: {
  busy: boolean
  children: ReactNode
}) {
  // The spinner fades in after a delay, so a quick answer shows none.
  const fade =
    "absolute inset-0 flex items-center justify-center transition-[opacity,filter] duration-200 ease-(--ease-out)"
  return (
    <span aria-hidden className="relative flex size-5 shrink-0">
      <span
        className={cn(
          fade,
          busy ? "opacity-0 blur-[2px] delay-300" : "opacity-100 delay-0"
        )}
      >
        {children}
      </span>
      <span
        className={cn(
          fade,
          busy ? "opacity-100 delay-300" : "opacity-0 blur-[2px] delay-0"
        )}
      >
        <SpinnerIcon
          className="size-5"
          still={reducedMotion()}
          style={{ animationPlayState: busy ? "running" : "paused" }}
        />
      </span>
    </span>
  )
}

/** Says plainly that the desktop can't be used; if it lasts, offers details to copy with the problem's code. Keyed
 * by that code, so it remounts per problem and knows when it began. */
function Unavailable({ problem }: { problem: Problem }) {
  const t = useT()
  const began = useRef<Date | null>(null)
  const [lasting, setLasting] = useState(false)
  useEffect(() => {
    began.current = new Date()
    const timer = window.setTimeout(() => setLasting(true), REPORT_AFTER_MS)
    return () => window.clearTimeout(timer)
  }, [])
  const { copied, manual, copy } = useCopy()

  return (
    <>
      <OfflineIcon className="size-5 shrink-0 @max-sm:hidden" />
      <p className="font-medium text-neutral-100">{t.liveView.unavailable}</p>
      <p className="text-xs text-neutral-400">
        {t.liveView.recovering}
        <span aria-hidden className="loading-dots">
          <span>.</span>
          <span>.</span>
          <span>.</span>
        </span>
      </p>
      {import.meta.env.DEV && problem.code === "E-SERVICE" && (
        <p className="absolute top-2 right-3 text-xs text-neutral-500">
          local dev mode
        </p>
      )}
      {lasting && (
        <>
          <p className="mt-2 text-xs text-neutral-300">
            {t.liveView.stillDown}
          </p>
          <Button
            variant="ghost"
            size="xs"
            className="bg-white/10 text-neutral-100 hover:bg-white/20 hover:text-white"
            onClick={() =>
              copy(problemReport(problem, began.current ?? new Date()))
            }
          >
            {copied ? (
              <CheckIcon data-icon="inline-start" className="size-4" />
            ) : (
              <CopyIcon data-icon="inline-start" className="size-4" />
            )}
            <span aria-live="polite">
              {copied ? t.common.copied : t.common.copyDetails}
            </span>
          </Button>
          {manual && (
            <pre className="max-w-full shrink-0 overflow-x-auto rounded-md bg-black/40 px-3 py-2 text-left font-mono text-xs leading-4 text-neutral-300 select-all">
              {manual}
            </pre>
          )}
        </>
      )}
    </>
  )
}

/** No computer is connected. Not an error, so it only points to the settings. */
function NoComputer() {
  const t = useT()
  return (
    <div className="absolute inset-0 flex flex-col items-center justify-center gap-1.5 p-6 text-center text-sm">
      <MonitorIcon className="mb-0.5 size-6 text-muted-foreground" />
      <p className="font-medium">{t.liveView.none}</p>
      <Button
        variant="outline"
        size="sm"
        className="mt-2"
        onClick={() => {
          // Settings open on the page, which is hidden while the live view is full screen.
          if (document.fullscreenElement) void document.exitFullscreen()
          openSettings("computers")
        }}
      >
        {t.liveView.openSettings}
      </Button>
    </div>
  )
}

/** What the desktop agent is doing and for how long, repeated from the work group since the live view can cover the
 * conversation. Hidden while the takeover tint is in. `shown`: the agent has the desktop and no step awaits approval.
 * On return the timer stays stopped until the run's log says how long the user had the desktop. */
function WorkNow({
  task,
  shown,
  userSince,
}: {
  task: Task | null
  shown: boolean
  userSince: number | null // when the user took the desktop, per the status
}) {
  const { worked } = useTaskClock(task, userSince, task !== null)
  const doing = useDoingNow(task)
  if (!task) return null
  return (
    <p
      aria-hidden={!shown}
      data-hidden={shown ? undefined : ""}
      className="absolute inset-x-0 bottom-full mb-2.5 flex items-center gap-2 text-sm text-muted-foreground transition-[opacity,filter,translate] duration-250 ease-(--ease-out) data-hidden:translate-y-1 data-hidden:opacity-0 data-hidden:blur-[2px] data-hidden:duration-200 motion-reduce:transition-opacity"
    >
      <SpinnerIcon className="size-4" />
      <span className="shimmer min-w-0 truncate">{doing}</span>
      <span className="ml-auto shrink-0 tabular-nums opacity-70">
        {formatDuration(worked)}
      </span>
    </p>
  )
}

/** The live desktop over WebRTC; the user's mouse and keyboard reach it after a takeover. When it covers the
 * conversation it also asks for approvals, since the composer is out of sight. */
export function LiveView({
  status,
  desktop,
  offline,
  onTakeover,
  onReturn,
  focusScreen = false,
  onScreenFocused,
  approval: asked = null,
  onAnswer,
  onClose,
  expanded = false,
  onExpand,
  className,
}: {
  status: Status | null
  desktop: DesktopStatus | null // null while no computer is connected
  offline: boolean
  /** Ask for control or give it back. Resolves true once the runtime has done it. */
  onTakeover: () => Promise<boolean>
  onReturn: () => Promise<boolean>
  /** Set when the user took over from outside the live view (the composer, a notice), to move the keyboard there. */
  focusScreen?: boolean
  onScreenFocused?: () => void
  approval?: Approval | null
  onAnswer?: (decision: Decision, note: string) => Promise<boolean> // true once answered
  onClose?: () => void
  /** In a side panel: whether it fills the page, and the toggle. */
  expanded?: boolean
  onExpand?: () => void
  className?: string
}) {
  const t = useT()
  const root = useRef<HTMLElement>(null)
  const fullscreen = useFullscreen(root)
  // Beside the conversation, the composer asks for approvals. When the live view covers it, the live view asks.
  const approval = !onExpand || expanded || fullscreen ? asked : null
  const owner = desktop?.control.owner ?? "agent"
  const user = owner === "user"
  const { stream, state, send, pointer } = useLive(
    status?.ice_servers ?? null,
    desktop?.id ?? null
  )
  // The active run's events feed the line above the screen, and swing the pointer while the agent picks a step.
  const active = desktop?.active ?? null
  const log = useRunLog(active)
  const events = useMemo(
    () =>
      active ? mergeSession([{ id: active, events: log }], false).events : log,
    [active, log]
  )
  const task = runningTask(useThread(events))
  const thinking = task?.agent === "computer" && !stepUnderWay(task)
  // The owner asked for, until the runtime answers. The pill shows the actual owner, so its words change only once.
  const [pending, setPending] = useState<Owner | null>(null)
  const [slow, setSlow] = useState(false)
  const lockedUntil = useRef(0)
  const lastShown = useRef(owner)
  useEffect(() => {
    if (lastShown.current === owner) return
    lastShown.current = owner
    lockedUntil.current = performance.now() + SWITCH_LOCK_MS
  }, [owner])
  // A failed takeover or return, flashed over the screen. `tookOver` moves the keyboard to the desktop.
  const [failed, setFailed] = useFlash<Owner>(NUDGE_MS)
  const [tookOver, setTookOver] = useState(false)
  /** Ask to change control, unless the pill has only just switched. `at` is the click's time (performance.now). */
  const request = async (
    next: Owner,
    ask: () => Promise<boolean>,
    at: number
  ) => {
    if (pending || at < lockedUntil.current) return
    lockedUntil.current = at + SWITCH_LOCK_MS
    setFailed(null)
    setPending(next)
    const timer =
      next === "user"
        ? window.setTimeout(() => setSlow(true), TAKING_AFTER_MS)
        : 0
    if (await ask()) {
      if (next === "user") setTookOver(true)
    } else {
      setFailed(next)
    }
    window.clearTimeout(timer)
    setPending(null)
    setSlow(false)
  }
  const waiting = pending === "user"
  // What the pill shows: who has control, or only a "taking over" button while a slow takeover waits on the runtime.
  const face = waiting && slow && !user ? "taking" : owner

  const problem = problemOf(desktop, offline)
  const none = !!status && !offline && !desktop
  // Input is off while the desktop can't be reached. The screen says so, and nothing typed would arrive.
  const interactive = user && state === "live" && !problem
  // Says why there is no video; fades once it arrives.
  const [covered, uncovering] = usePresence(
    !!problem || state !== "live",
    REVEAL_MS
  )

  // Draw the frame on a canvas where the browser can (decided before first paint), else a plain ring (index.css).
  const [liquid] = useState(canDrawLiquid)
  const stage = useRef<HTMLDivElement>(null)
  const pill = useRef<HTMLDivElement>(null)
  // The pill's button. The liquid frame draws its tab around it, and its text rolls along with the label's.
  const control = useRef<HTMLButtonElement>(null)
  const keyboard = useRef<HTMLTextAreaElement>(null)
  const screenBox = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const surface = useRef<LiquidTakeover | null>(null)
  useLayoutEffect(() => {
    if (!liquid || !canvas.current) return
    const drawn = createLiquidTakeover(canvas.current, () => {
      const button = control.current
      return screenBox.current && pill.current && button
        ? { screen: screenBox.current, pill: pill.current, button }
        : null
    })
    surface.current = drawn
    return () => {
      drawn?.dispose()
      surface.current = null
    }
  }, [liquid])
  // No frame while the desktop can't be reached, since nobody is operating it.
  const framed = !problem && user
  useLayoutEffect(() => surface.current?.setTarget(framed), [framed])

  // Roll the label and button texts when the face changes. Widths are measured before the switch; interrupted
  // animations resume where they are. While a takeover waits the label is empty, so the button glides to the middle.
  const label = useRef<HTMLSpanElement>(null)
  const widths = useRef<number[]>([])
  const resizes = useRef<Animation[]>([])
  const sizedFor = useRef(face)
  useLayoutEffect(() => {
    const parts = [label.current, control.current]
    const measure = () =>
      parts.map((part) => part?.getBoundingClientRect().width ?? 0)
    const resizing = resizes.current.some(
      (animation) => animation.playState === "running"
    )
    const left = sizedFor.current
    if (left === face) {
      if (!resizing) widths.current = measure()
      return
    }
    sizedFor.current = face
    // If it switched again mid-resize, start from the current widths.
    const before = resizing ? measure() : widths.current
    for (const animation of resizes.current) animation.cancel()
    resizes.current = []
    widths.current = measure()
    // With motion reduced the texts only fade, and the widths change at once.
    const reduced = reducedMotion()
    parts.forEach((part, i) => {
      // While a takeover waits, the label may narrow to nothing and later open from it.
      const [from, to] = [before[i], widths.current[i]]
      if (reduced || !part || from === undefined || from === to) return
      resizes.current.push(
        part.animate({ width: [`${from}px`, `${to}px`] }, RESIZE)
      )
    })
    const up = face === "agent" ? -1 : 1
    const labelGrows = widths.current[0] > before[0]
    const texts = pill.current?.querySelectorAll<HTMLElement>("[data-text]")
    for (const text of texts ?? []) {
      const rise = reduced ? 0 : ROLL_RISE * up
      const blur = reduced ? "none" : ROLL_BLUR
      const rolling = text.getAnimations()
      const style = getComputedStyle(text)
      const from = rolling.length
        ? {
            opacity: style.opacity,
            transform: style.transform,
            filter: style.filter,
          }
        : null
      for (const animation of rolling) animation.cancel()
      if (text.dataset.text !== face) {
        // Only what was showing leaves; a text hidden all along stays so.
        if (!from && text.dataset.text !== left) continue
        text.animate(
          [
            from ?? { opacity: 1, transform: "none", filter: "none" },
            {
              opacity: 0,
              transform: `translateY(${-rise}px)`,
              filter: blur,
            },
          ],
          ROLL_OUT
        )
        continue
      }
      const late = labelGrows && text.closest("[data-label]")
      text.animate(
        [
          from ?? {
            opacity: 0,
            transform: `translateY(${rise}px)`,
            filter: blur,
          },
          { opacity: 1, transform: "none", filter: "none" },
        ],
        { ...ROLL_IN, delay: from ? 0 : late ? ROLL_IN_LATE_MS : ROLL_IN.delay }
      )
    }
  })

  // Full screen, the corner button leaves full screen. Otherwise it expands or shrinks the panel, or else closes it.
  const corner = fullscreen
    ? {
        label: t.liveView.exitFullscreen,
        onClick: () => void document.exitFullscreen(),
        pressed: undefined,
      }
    : onExpand
      ? {
          label: expanded ? t.tabs.shrink : t.tabs.expand,
          onClick: onExpand,
          pressed: expanded,
        }
      : onClose && {
          label: t.tabs.hide,
          onClick: onClose,
          pressed: undefined,
        }
  // Holding the expand button shows the live view full screen instead, where the browser allows it (not on iPhone).
  const holds = !!onExpand && !fullscreen && document.fullscreenEnabled
  const hold = useHoldForFullscreen(root, holds)
  // Full screen always uses the chosen dark theme, like a film.
  const dark = useAppearance().themes.dark

  return (
    <aside
      ref={root}
      data-mode={fullscreen ? "dark" : undefined}
      style={fullscreen ? themeStyle(dark, "dark") : undefined}
      className={cn(
        "relative flex min-h-0 flex-col bg-background text-foreground",
        className
      )}
      aria-label={t.liveView.label}
    >
      {corner && (
        <CornerButton
          label={corner.label}
          pressed={corner.pressed}
          beside={!!onExpand && !fullscreen}
          hint={
            holds && (
              <span className="opacity-60">{t.liveView.holdFullscreen}</span>
            )
          }
          {...hold.handlers}
          // Keep focus where it was (the desktop, during a takeover), so the next key shows no focus ring here.
          onMouseDown={(event) => event.preventDefault()}
          onClick={() => {
            if (!hold.held()) corner.onClick()
          }}
        />
      )}

      {/* data-control drives the takeover styles in index.css; unset while the desktop can't be reached. */}
      <div
        ref={stage}
        data-control={problem ? undefined : owner}
        data-liquid={liquid || undefined}
        inert={none}
        className={cn(
          "flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto px-5",
          fullscreen ? "py-4" : "py-12",
          none && "invisible"
        )}
      >
        {/* As wide as fits the height left by the stage's padding, the line above, the pill (12rem, or 8rem full
          screen) and an approval bar (5rem). Isolated, so the layers stack: screen, pill background, tint, text. */}
        <div
          className="@container relative isolate mt-7.5 flex shrink-0 flex-col items-center"
          style={{
            width: `min(100%, calc((100svh - ${(fullscreen ? 8 : 12) + (approval ? 5 : 0)}rem) * 1.6))`,
          }}
        >
          {liquid && (
            <canvas ref={canvas} aria-hidden className="takeover-canvas" />
          )}
          {active && (
            <WorkNow
              key={active}
              task={task}
              shown={!user && !problem && desktop?.approval?.run !== active}
              userSince={userSince(desktop)}
            />
          )}
          <div className="relative w-full">
            {/* Square like the desktop, so nothing is cut off and the frame (SCREEN_RADIUS in liquid-takeover.ts) has
              no curve to follow. */}
            <div
              ref={screenBox}
              className="takeover-screen relative aspect-[16/10] overflow-hidden bg-neutral-950"
            >
              <RemoteScreen
                stream={stream}
                interactive={interactive}
                send={send}
                pointer={pointer}
                thinking={thinking}
                notice={
                  failed === "user"
                    ? t.liveView.takeoverFailed
                    : failed === "agent"
                      ? t.liveView.returnFailed
                      : null
                }
                focus={focusScreen || tookOver}
                onFocused={() => {
                  setTookOver(false)
                  onScreenFocused?.()
                }}
                keyboard={keyboard}
              />
              {covered && (
                <div
                  inert={uncovering}
                  className={cn(
                    "absolute inset-0 flex flex-col items-center justify-center-safe gap-2 overflow-y-auto bg-neutral-950/85 p-6 text-center text-sm text-neutral-200 transition-opacity duration-200 ease-(--ease-out) @max-sm:p-4",
                    uncovering && "opacity-0"
                  )}
                >
                  {problem ? (
                    <Unavailable key={problem.code} problem={problem} />
                  ) : (
                    // Shown after a delay, so a quick connection shows no spinner. Once shown, it stays on retries.
                    <span className="flex flex-col items-center gap-2 transition-opacity delay-300 duration-200 ease-(--ease-out) starting:opacity-0">
                      <Spinner className="size-5" />
                      {state === "retrying"
                        ? t.connection.reconnecting
                        : t.liveView.connecting}
                    </span>
                  )}
                </div>
              )}
            </div>
          </div>

          {/* Hidden but keeping its space while the desktop is unreachable or has no video, so the screen doesn't
            shift. With only the video missing, the user can still hand back: that needs no view. */}
          <div ref={pill} className="takeover-pill">
            <span aria-hidden className="takeover-pill-bg" />
            {/* One label and one button hold every text (slot), so a switch rolls them in place. */}
            <span
              className={cn(
                "relative z-[3] flex items-center transition-[opacity,visibility] duration-200 ease-(--ease-out)",
                (problem || (state !== "live" && !user && !pending)) &&
                  "invisible opacity-0"
              )}
            >
              {/* Below 20rem the tab would outgrow the frame's straight bottom edge, so only the button shows. */}
              <span className="flex items-center text-sm whitespace-nowrap @max-xs:hidden">
                {status ? (
                  <span
                    ref={label}
                    data-label
                    className="relative flex justify-end"
                  >
                    <span
                      data-text="agent"
                      aria-hidden={face !== "agent"}
                      className={cn(
                        slot(face === "agent", "end"),
                        "pr-3 pl-3.5"
                      )}
                    >
                      {t.liveView.agent}
                      {t.liveView.control}
                    </span>
                    <span
                      data-text="user"
                      aria-hidden={face !== "user"}
                      className={cn(
                        slot(face === "user", "end"),
                        "pr-3 pl-3.5 text-white"
                      )}
                    >
                      {t.liveView.you}
                      {t.liveView.control}
                    </span>
                  </span>
                ) : (
                  <span className="pr-3 pl-3.5">{t.liveView.connecting}</span>
                )}
              </span>
              {/* On touch screens only this button brings up the keyboard, since a tap on the screen just clicks the
                desktop. The tap must not take focus from the field, or the keyboard would close as it opens. */}
              {interactive && (
                <Button
                  size="icon-lg"
                  className="me-1.5 hidden rounded-full bg-black/15 text-white hover:bg-black/25 pointer-coarse:inline-flex"
                  aria-label={t.liveView.keyboardButton}
                  onPointerDown={(event) => event.preventDefault()}
                  onClick={() => {
                    const field = keyboard.current
                    if (document.activeElement === field) field?.blur()
                    else field?.focus({ preventScroll: true })
                  }}
                >
                  <KeyboardIcon className="size-5" />
                </Button>
              )}
              <Button
                ref={control}
                size="lg"
                className={cn(
                  "relative overflow-hidden rounded-full px-4 aria-busy:disabled:opacity-100",
                  user && "bg-black/15 hover:bg-black/25"
                )}
                aria-busy={!!pending}
                aria-label={
                  pending
                    ? pending === "agent"
                      ? t.liveView.returningControl
                      : t.liveView.takingOver
                    : user
                      ? t.liveView.returnControl
                      : t.liveView.takeOver
                }
                onClick={(event) =>
                  user
                    ? request("agent", onReturn, event.timeStamp)
                    : !waiting && request("user", onTakeover, event.timeStamp)
                }
                disabled={!!pending || (!user && (!status || state !== "live"))}
              >
                <span
                  data-text="agent"
                  aria-hidden={face !== "agent"}
                  className={cn(
                    slot(face === "agent", "center"),
                    "text-primary-foreground"
                  )}
                >
                  <PointingHandIcon className="size-5" />
                  {t.liveView.takeOver}
                </span>
                <span
                  data-text="taking"
                  aria-hidden={face !== "taking"}
                  className={cn(
                    slot(face === "taking", "center"),
                    "text-primary-foreground"
                  )}
                >
                  <SpinnerIcon
                    className="size-5"
                    still={reducedMotion()}
                    style={{
                      animationPlayState:
                        face === "taking" ? "running" : "paused",
                    }}
                  />
                  {t.liveView.takingOver}
                </span>
                <span
                  data-text="user"
                  aria-hidden={face !== "user"}
                  className={cn(slot(face === "user", "center"), "text-white")}
                >
                  <ControlActionIcon busy={pending === "agent"}>
                    <CursorEnterIcon />
                  </ControlActionIcon>
                  {t.liveView.returnControl}
                </span>
              </Button>
            </span>
          </div>
        </div>
        {approval && onAnswer && (
          <ApprovalBar
            key={approval.id}
            approval={approval}
            onAnswer={onAnswer}
          />
        )}
      </div>
      {none && <NoComputer />}
    </aside>
  )
}

/** Whether `root` is full screen. The browser's own Esc or a swipe can end it, so this listens to the page. */
function useFullscreen(root: RefObject<HTMLElement | null>) {
  const [fullscreen, setFullscreen] = useState(false)
  useEffect(() => {
    const changed = () =>
      setFullscreen(document.fullscreenElement === root.current)
    document.addEventListener("fullscreenchange", changed)
    return () => document.removeEventListener("fullscreenchange", changed)
  }, [root])
  return fullscreen
}

/** Expand-button handlers that show `root` full screen once held, plus `held()` to ignore the click after. A mouse
 * press counts as a user gesture but a touch only once lifted, so a held touch asks again on release. The release is
 * watched on the window, since full screen moves the button from under the pointer. */
function useHoldForFullscreen(
  root: RefObject<HTMLElement | null>,
  enabled: boolean
) {
  const timer = useRef(0)
  const held = useRef(false)
  const cancel = () => clearTimeout(timer.current)
  return {
    held: () => held.current,
    handlers: {
      onPointerDown: () => {
        if (!enabled) return
        timer.current = window.setTimeout(() => {
          held.current = true
          showFullscreen(root.current)
        }, HOLD_MS)
        const released = () => {
          cancel()
          if (held.current && !document.fullscreenElement)
            showFullscreen(root.current)
          // Reset after the click this release triggers, if any.
          setTimeout(() => (held.current = false))
        }
        window.addEventListener("pointerup", released, { once: true })
      },
      onPointerLeave: cancel,
      onPointerCancel: cancel,
    },
  }
}

/** Show `root` full screen. Where the browser allows it (Chrome and Edge), Esc then goes to the desktop like any
 * other key, and holding Esc leaves full screen. */
function showFullscreen(root: HTMLElement | null) {
  const keyboard = (
    navigator as { keyboard?: { lock(keys: string[]): Promise<void> } }
  ).keyboard
  root
    ?.requestFullscreen()
    .then(() => keyboard?.lock(["Escape"]))
    .catch(() => {})
}

/** Approval buttons for when the live view covers the composer; shortcuts and rejection notes stay there. */
function ApprovalBar({
  approval,
  onAnswer,
}: {
  approval: Approval
  onAnswer: (decision: Decision, note: string) => Promise<boolean>
}) {
  const t = useT()
  const [answering, setAnswering] = useState(false)
  async function answer(decision: Decision) {
    setAnswering(true)
    if (!(await onAnswer(decision, ""))) setAnswering(false)
  }
  return (
    <div className="mt-6 w-full max-w-3xl shrink-0">
      <div className="flex w-full animate-in flex-wrap items-center justify-end gap-x-3 gap-y-2 rounded-4xl border bg-composer p-2 pl-3 shadow-[0_2px_8px_rgb(0_0_0/0.04)] duration-200 ease-(--ease-out) fade-in slide-in-from-bottom-1 motion-reduce:animate-none">
        <div className="flex min-h-10 min-w-0 flex-[1_1_14rem] items-center gap-2.5 pr-2 pl-1">
          <HandIcon className="size-5 shrink-0 text-warning" />
          <p role="status" className="min-w-0 text-sm text-pretty">
            {t.composer.approval.ask(approval.consequence, approval.on)}
          </p>
        </div>
        <AnswerPair
          decline={{
            label: t.composer.approval.decline,
            onClick: () => answer("reject"),
            disabled: answering,
          }}
          accept={{
            label: t.composer.approval.approve,
            onClick: () => answer("approve"),
            disabled: answering,
          }}
        />
      </div>
    </div>
  )
}
