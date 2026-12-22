import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ComponentType,
  type SVGProps,
} from "react"
import { cn } from "cn"

import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceDescription,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from "@/components/ui/trace"
import { useDoingNow } from "@/hooks/use-doing-now"
import { useTaskClock } from "@/hooks/use-task-clock"
import { describeAction, formatDuration } from "@/lib/format"
import { useT } from "@/lib/i18n"
import {
  awaitingDesktop,
  isPlanLine,
  phasesOf,
  stepTool,
  stepUnderWay,
  type Task,
  type TaskEntry,
} from "@/lib/thread"
import {
  AgentIcon,
  CodeIcon,
  InfoIcon,
  MonitorIcon,
  OfflineIcon,
  PauseCircleIcon,
  ToolIcon,
} from "@/components/icons"
import { Markdown } from "@/components/markdown/markdown"
import { FollowingLine } from "@/components/memory/lines"
import {
  PhaseLine,
  PlainLine,
  PlanLine,
  StepLine,
  Thumbnail,
} from "@/components/conversation/steps"

// Keyed by the agent's name (agent/subagent.py).
const AGENT_ICONS: Record<string, ComponentType<SVGProps<SVGSVGElement>>> = {
  computer: MonitorIcon,
  coding: CodeIcon,
}

const REPORT = "arrive-line space-y-1.5 pt-1 text-sm leading-6"

/** Delegated work, folded until opened. Duration excludes user waits. */
export function TaskGroup({
  task,
  run,
  active,
  last,
  approving,
  takingOver,
  userSince,
  disconnected,
  full,
  onFull,
  onOpenShot,
  onOpenLive,
}: {
  task: Task
  run: string
  active: boolean // the run is in progress
  last: number | null // the run's last event, for a task that never ended
  approving: string | null // what the step waiting for approval will do
  takingOver: boolean // the composer shows its request to take over the desktop
  userSince: number | null // when the user took the desktop, per the status
  disconnected: boolean
  full: boolean // opened to show every step with its screen; folded until then, even while working
  onFull: (full: boolean) => void
  onOpenShot: (step: string) => void
  onOpenLive: () => void
}) {
  const t = useT()
  const running = task.outcome === "running" && active
  const controls = task.entries.filter((entry) => entry.kind === "control")
  // Whether the user has the desktop, per the status, which knows at once (`took`), or per the log (`logged`).
  const logged = awaitingDesktop(task)
  const { took, worked: elapsed } = useTaskClock(task, userSince, running, last)
  const doingLabel = useDoingNow(task)
  const paused = running && (took !== null || logged)
  // Not moving while it waits for the user or the desktop.
  const moving =
    running && !paused && !takingOver && !disconnected && approving === null
  // Shown on its line in place of what it does.
  const held =
    !running || moving
      ? null
      : disconnected
        ? t.run.work.waiting.desktop
        : paused
          ? t.run.work.waiting.control
          : takingOver
            ? t.run.work.waiting.takeover
            : t.run.work.waiting.approval
  const stopped =
    task.outcome === "stopped" || (!running && task.outcome === "running")
  const failed = task.outcome === "failed"
  const Kind = AGENT_ICONS[task.agent] ?? ToolIcon
  const shots = task.entries.flatMap((entry) =>
    entry.kind === "step" && entry.step.action?.screenshot
      ? [entry.step.action.screenshot]
      : []
  )
  const liveShot = shots.at(-1) ?? null
  const underWay = running ? stepUnderWay(task) : null
  const ended = !active
  const doing = moving ? doingLabel : t.run.work.working
  // After the title: while folded, what it does or waits for; once ended, nothing unless it failed or was stopped.
  const now = full
    ? ""
    : running
      ? (held ?? doing)
      : failed
        ? t.run.work.failed
        : stopped
          ? t.run.work.stopped
          : ""
  const parts = phasesOf(task.entries)
  // The phase in progress stays open while it runs; the others show a summary until opened.
  const current = running
    ? parts.findLast((part) => part.kind === "phase")
    : undefined

  // The same animated dots as the live view.
  const reconnecting = (
    <>
      {t.run.work.reconnecting}
      <span aria-hidden className="loading-dots">
        <span>.</span>
        <span>.</span>
        <span>.</span>
      </span>
    </>
  )

  const line = (entry: TaskEntry) => {
    switch (entry.kind) {
      case "step": {
        // In progress unless the user has the desktop; then what it was about to do waits for them.
        const under = entry.step === underWay && !paused
        const { tool, args } = stepTool(entry.step)
        // An unanswered takeover request, shown like a step awaiting approval.
        const asking =
          takingOver && entry.step === underWay && tool === "request_takeover"
        // Hidden while the composer asks about it, just below.
        if (under && approving) return null
        if (isPlanLine(entry.step))
          return <PlanLine key={entry.key} step={entry.step} waiting={under} />
        return (
          <StepLine
            key={entry.key}
            step={entry.step}
            run={run}
            running={under && !asking}
            waiting={asking ? describeAction(tool, args).label : null}
            full={full}
            ended={ended}
            onOpenShot={onOpenShot}
          />
        )
      }
      case "note":
        return (
          <PlainLine key={entry.key} icon={<InfoIcon />}>
            {entry.text}
          </PlainLine>
        )
      case "memory":
        return <FollowingLine key={entry.key} id={entry.id} text={entry.text} />
      case "control":
        return turnLine(entry.key, entry.seconds)
      case "offline": {
        // Reconnecting while the desktop is gone, then how long it was gone, or that it didn't come back in time.
        const { key, seconds, gaveUp } = entry
        const back = seconds !== null
        const time = back ? formatDuration(seconds) : ""
        return (
          <PlainLine key={key} icon={<OfflineIcon />}>
            <span className="swap">
              <span data-hidden={back ? "before" : undefined}>
                {reconnecting}
              </span>
              <span data-hidden={back ? undefined : ""}>
                {back &&
                  (gaveUp
                    ? t.run.work.gaveUp(time)
                    : t.run.work.wasOffline(time))}
              </span>
            </span>
          </PlainLine>
        )
      }
    }
  }

  // The user's turn at the desktop: paused while they have it, then how long they had it. A pending takeover request
  // covers it; while the desktop is gone it says so, since nobody controls it.
  const turnLine = (key: string, seconds: number | null) => {
    if (seconds === null && running && takingOver) return null
    const back = seconds !== null
    const gone = !back && running && disconnected
    return (
      <PlainLine
        key={key}
        icon={
          <span className="swap">
            <PauseCircleIcon data-hidden={gone ? "" : undefined} />
            <OfflineIcon data-hidden={gone ? undefined : ""} />
          </span>
        }
      >
        <span className="swap">
          <span data-hidden={back || gone ? "before" : undefined}>
            {running ? t.run.work.paused : t.run.work.tookOver}
          </span>
          <span data-hidden={gone ? undefined : ""}>{reconnecting}</span>
          <span data-hidden={back ? undefined : ""}>
            {back && t.run.work.operated(formatDuration(seconds))}
          </span>
        </span>
      </PlainLine>
    )
  }
  // A turn line from the status uses the key and place the log will give it (thread.ts), so it stays the same line.
  const opened =
    paused && !logged ? turnLine(`control-${controls.length}`, null) : null
  const lines = parts.map((part, index) =>
    part.kind !== "phase" ? (
      line(part)
    ) : (
      <PhaseLine
        key={part.key}
        phase={part}
        icon={Kind}
        current={part === current}
        lines={[
          ...part.entries.map(line),
          index === parts.length - 1 && opened,
        ]}
      />
    )
  )
  if (opened && parts.at(-1)?.kind !== "phase") lines.push(opened)

  return (
    <Trace className="arrive-line gap-0">
      <TraceCollapsible open={full} onOpenChange={onFull}>
        <div className="flex min-w-0 items-center gap-3">
          <TraceCollapsibleTrigger>
            <TraceLine
              status={failed ? "error" : undefined}
              className="min-h-7"
            >
              <TraceIcon>
                <AgentIcon
                  className={cn("size-4", !running && "text-muted-foreground")}
                />
              </TraceIcon>
              <TraceTitle
                className={cn(
                  "max-w-80 shrink-0",
                  !running && "text-muted-foreground"
                )}
              >
                {task.title}
              </TraceTitle>
              {/* What it is doing now, or how it ended, swapping in place. Then the duration. */}
              {/* Its own leading space, not the line's gap, so the box closes up when empty. */}
              <span className="-ml-2 min-w-0 truncate text-muted-foreground">
                <SwapText
                  text={now && `\u2002${now}`}
                  className={cn(moving && "shimmer")}
                />
              </span>
              <TraceDescription>{formatDuration(elapsed)}</TraceDescription>
            </TraceLine>
          </TraceCollapsibleTrigger>
          {running && !disconnected && liveShot && (
            <Thumbnail
              key="live"
              run={run}
              name={liveShot}
              label={t.run.work.live}
              live
              onOpen={onOpenLive}
            />
          )}
        </div>
        <TraceCollapsibleContent className="space-y-0.5">
          {lines}
          {/* The agent's report, without an icon: it is what the agent said, not a step. */}
          {!running && task.outcome === "done" && task.result && (
            <Markdown text={task.result} className={REPORT} />
          )}
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
  )
}

// Old text is removed once its 150ms exit (index.css swap-text) has run.
const SWAP_MS = 200

/** Old text leaves upward as new text rises, and the box eases to the new width (index.css swap-text). */
function SwapText({ text, className }: { text: string; className?: string }) {
  type Line = { key: number; text: string; leaving: boolean }
  const [lines, setLines] = useState<Line[]>(() => [
    { key: 0, text, leaving: false },
  ])
  const current = lines.findLast((line) => !line.leaving)!
  if (current.text !== text)
    setLines([
      ...lines.map((line) => ({ ...line, leaving: true })),
      { key: current.key + 1, text, leaving: false },
    ])
  const leaving = lines.some((line) => line.leaving)
  useEffect(() => {
    if (!leaving) return
    const timer = window.setTimeout(
      () => setLines((all) => all.filter((line) => !line.leaving)),
      SWAP_MS
    )
    return () => window.clearTimeout(timer)
  }, [leaving, current.key])
  // Measured off-screen on change or when the line comes into view. Hidden text (in a folded group) has no width, so
  // the box is left to fit it.
  const sizer = useRef<HTMLSpanElement>(null)
  const [width, setWidth] = useState<number | null>(null)
  useLayoutEffect(() => {
    const words = sizer.current
    if (!words) return
    const measure = () => {
      // Rounded up, since a width a fraction short would end the text in an ellipsis.
      const measured = Math.ceil(words.getBoundingClientRect().width)
      setWidth(measured > 0 || !words.textContent ? measured : null)
    }
    measure()
    const observer = new ResizeObserver(measure)
    observer.observe(words)
    return () => observer.disconnect()
  }, [])
  return (
    <span className="swap-text" style={width === null ? undefined : { width }}>
      <span ref={sizer} data-sizer aria-hidden>
        {text}
      </span>
      {lines.map((line) => (
        <span
          key={line.key}
          data-line={line.leaving ? "leave" : "enter"}
          aria-hidden={line.leaving || undefined}
          className={className}
        >
          {line.text}
        </span>
      ))}
    </span>
  )
}
