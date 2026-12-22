import { type CSSProperties, type ReactNode } from "react"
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
import { useNow } from "@/hooks/use-now"
import { formatDuration } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { type Task } from "@/lib/thread"
import { AgentIcon } from "@/components/icons"
import { Thumbnail } from "@/components/conversation/steps"

// The most agent icons drawn side by side in the group's line.
const STACKED = 4

/** A run's agents as one line: their icons, how many are working and for how long. Opened, one line per agent. */
export function AgentsGroup({
  tasks,
  run,
  active,
  last,
  full,
  onFull,
  opened,
  onOpen,
  onOpenLive,
  task: group,
}: {
  tasks: Task[]
  run: string
  active: boolean
  last: number | null
  full: boolean
  onFull: (full: boolean) => void
  opened: (key: string) => boolean
  onOpen: (key: string, open: boolean) => void
  onOpenLive: () => void
  task: (
    task: Task,
    full: boolean,
    onFull: (full: boolean) => void
  ) => ReactNode
}) {
  const t = useT()
  const running = tasks.filter((task) => task.outcome === "running").length
  const working = active && running > 0
  const done = tasks.length - running
  const now = useNow(working)
  const started = Math.min(...tasks.map((task) => task.started))
  const until = working
    ? now
    : Math.max(...tasks.map((task) => task.ended ?? last ?? task.started))
  // The computer agent's latest screen, only while folded, since its own line shows it when opened.
  const computer =
    working && !full
      ? tasks.find(
          (task) => task.outcome === "running" && task.agent === "computer"
        )
      : undefined
  const liveShot = computer?.entries.findLast(
    (entry) => entry.kind === "step" && entry.step.action?.screenshot
  )
  // While working, the agents still at it; once done, all of them.
  const count = working ? running : tasks.length
  const title = working
    ? t.run.agents.working(count)
    : t.run.agents.worked(count)
  // The count pops in separately.
  const [before, after] = title.split(String(count))
  return (
    <Trace className="arrive-line gap-0">
      <TraceCollapsible open={full} onOpenChange={onFull}>
        <div className="flex min-w-0 items-center gap-3">
          <TraceCollapsibleTrigger>
            <TraceLine className="min-h-7">
              <TraceIcon className="size-auto">
                <span className="flex items-center">
                  {tasks.slice(0, STACKED).map((task, index) => (
                    <span
                      key={task.key}
                      className={cn(
                        "flex size-5 shrink-0 items-center justify-center rounded-full bg-background ring-1 ring-border",
                        index > 0 && "grow-in -ml-1.5"
                      )}
                    >
                      <AgentIcon className="size-3.5" />
                    </span>
                  ))}
                </span>
              </TraceIcon>
              <TraceTitle>
                {/* The words rise into place when they change. The count has its own key, so its digits pop in. */}
                <span
                  key={String(working)}
                  className={cn("reveal", working && "shimmer")}
                >
                  {before}
                  <span key={count} className="inline-flex">
                    {String(count)
                      .split("")
                      .map((digit, n) => (
                        <span
                          key={n}
                          className="pop-in"
                          style={{ "--digit": n } as CSSProperties}
                        >
                          {digit}
                        </span>
                      ))}
                  </span>
                  {after}
                </span>
              </TraceTitle>
              <TraceDescription>
                {working && done > 0 && `${t.run.agents.done(done)} · `}
                {formatDuration(Math.max(0, until - started))}
              </TraceDescription>
            </TraceLine>
          </TraceCollapsibleTrigger>
          {liveShot?.kind === "step" && liveShot.step.action?.screenshot && (
            <Thumbnail
              key="live"
              run={run}
              name={liveShot.step.action.screenshot}
              label={t.run.work.live}
              live
              onOpen={onOpenLive}
            />
          )}
        </div>
        <TraceCollapsibleContent className="space-y-1 pl-2">
          {tasks.map((task, line) => (
            <div
              key={task.key}
              className="reveal"
              style={{ "--line": line } as CSSProperties}
            >
              {group(task, opened(task.key), (open) => onOpen(task.key, open))}
            </div>
          ))}
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
  )
}
