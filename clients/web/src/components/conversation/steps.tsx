import {
  useState,
  type ComponentType,
  type ReactNode,
  type SVGProps,
} from "react"
import { cn } from "cn"

import { Collapsible } from "@/components/ui/collapsible"
import {
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceIcon,
  TraceLine,
  TraceLineContent,
  TraceTitle,
} from "@/components/ui/trace"
import { screenshotUrl, type ActionReason } from "@/lib/api"
import { describeAction, describeActions, stepCode } from "@/lib/format"
import { useT } from "@/lib/i18n"
import type { Messages } from "@/locales/zh-Hant"
import { stepFailed, stepTool, type Phase, type Step } from "@/lib/thread"
import {
  CheckCircleIcon,
  ChevronRightIcon,
  HandIcon,
  NoSignIcon,
  QuestionIcon,
  SpinnerIcon,
  XCircleIcon,
} from "@/components/icons"
import { Markdown } from "@/components/markdown/markdown"
import { ScreenshotPeek } from "@/components/screenshot-viewer"

/** The display text for why an action was held back, or null for one that ran or failed. */
export function skippedReason(
  reason: ActionReason | null | undefined,
  result: string,
  t: Messages
): string | null {
  if (!reason) return null
  return reason in t.run.skipped
    ? t.run.skipped[reason as keyof Messages["run"]["skipped"]]
    : result.split("\n", 1)[0]
}

// The runtime's smallest thumbnail width (server.py THUMBNAIL_WIDTHS). These display 36px wide.
const THUMBNAIL_WIDTH = 160

/** The screen a finished step left, opening the run's screenshots; for the running step, the current screen with a
 * green dot, opening the live view. */
export function Thumbnail({
  run,
  name,
  label,
  live = false,
  onOpen,
}: {
  run: string
  name: string
  label: string
  live?: boolean
  onOpen: () => void
}) {
  return (
    <ScreenshotPeek run={run} name={name}>
      <button
        type="button"
        onClick={onOpen}
        aria-label={label}
        className="relative ml-auto flex shrink-0 arrive-line cursor-zoom-in rounded-xs outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <img
          src={screenshotUrl(run, name, THUMBNAIL_WIDTH)}
          alt=""
          width={36}
          height={24}
          loading="lazy"
          decoding="async"
          className="h-6 w-9 rounded-xs border bg-muted object-cover transition-opacity hover:opacity-85"
        />
        {live && (
          <span className="absolute -top-0.5 -right-0.5 size-2 rounded-full bg-success ring-2 ring-background" />
        )}
      </button>
    </ScreenshotPeek>
  )
}

/** Expandable action row with progress, result, approval details and screenshot. A failed one starts open. */
export function StepLine({
  step,
  run,
  running,
  waiting,
  full,
  ended,
  onOpenShot,
}: {
  step: Step
  run: string
  running: boolean
  waiting: string | null // shown instead of its action while it waits for the user
  full: boolean // every step shows its screen
  ended: boolean // the run is over, so a step still waiting for approval never ran
  onOpenShot: (step: string) => void // by the step's key
}) {
  const t = useT()
  // Null until the user opens or closes it; until then, open if the step failed.
  const [chosen, setChosen] = useState<boolean | null>(null)
  const { tool, args } = stepTool(step)
  const errored = step.action?.status === "error"
  const { icon: Icon, label } = describeAction(tool, args)
  // A failed command's first line is its error, already shown below. The rest of its output goes in the code block.
  const code = stepCode(tool, args, step.action?.result, errored)
  // An action held back on purpose didn't fail: it is struck through with the reason, not shown in red.
  const skipped = step.action
    ? skippedReason(step.action.reason, step.action.result, t)
    : null
  const failed = stepFailed(step)
  const error = failed ? step.action!.result.split("\n", 1)[0] : null
  const approval = step.approval
  const asked = !approval
    ? null
    : approval.outcome === "approved"
      ? approval.by === "auto"
        ? t.run.confirm.autoApproved(approval.note ?? "")
        : t.run.confirm.approved
      : approval.outcome
        ? null
        : ended
          ? t.run.confirm.unanswered
          : approval.autoReview && !approval.reviewed
            ? t.run.confirm.reviewing
            : null
  const shot = step.action?.screenshot ?? null
  const Mark = skipped
    ? NoSignIcon
    : failed
      ? XCircleIcon
      : waiting
        ? HandIcon
        : Icon
  const details = [asked, skipped, error].filter(Boolean)
  const opens =
    details.length > 0 || (shot !== null && !full) || Boolean(code?.code)
  const open = chosen ?? failed

  return (
    <Collapsible open={open && opens} className="arrive-line">
      <div className="flex min-w-0 items-center gap-3">
        <button
          type="button"
          onClick={() => setChosen(!open)}
          disabled={!opens}
          aria-expanded={opens ? open : undefined}
          className="group/step flex min-w-0 rounded-md text-left outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-default"
        >
          <TraceLine
            status={
              running && !waiting ? "running" : failed ? "error" : undefined
            }
            className={cn("min-h-7", waiting && "text-foreground")}
          >
            <TraceIcon>
              {/* The spinner, then its own icon, crossing over in the same spot. */}
              <span className="swap">
                <SpinnerIcon
                  className="size-4"
                  data-hidden={!running || waiting ? "" : undefined}
                />
                <Mark
                  className={cn("size-4", waiting && "text-warning")}
                  data-hidden={running && !waiting ? "" : undefined}
                />
              </span>
            </TraceIcon>
            {/* Struck through under ⊘: it didn't run. Opened, the reason says why. */}
            <TraceTitle className={cn(skipped && "line-through")}>
              {waiting ?? label}
            </TraceTitle>
            {opens && (
              <ChevronRightIcon
                aria-hidden
                className={cn(
                  "size-3.5 shrink-0 opacity-0 transition-[opacity,rotate] duration-250 ease-(--ease-out) group-hover/step:opacity-60 group-focus-visible/step:opacity-60 motion-reduce:transition-none",
                  open && "rotate-90 opacity-60"
                )}
              />
            )}
          </TraceLine>
        </button>
        {full && shot && (
          <Thumbnail
            run={run}
            name={shot}
            label={t.run.enlarge(label)}
            onOpen={() => onOpenShot(step.key)}
          />
        )}
      </div>
      <TraceLineContent className="mt-1 mb-2 ml-6 space-y-2 text-sm leading-5 text-muted-foreground">
        {details.map((text) => (
          <p key={text} className="whitespace-pre-wrap">
            {text}
          </p>
        ))}
        {code?.code && (
          <div className="max-h-80 overflow-auto rounded-lg bg-muted font-mono text-xs leading-5">
            <pre className="px-3 py-2 text-foreground">{code.code}</pre>
            {code.output && (
              <pre className="border-t border-border px-3 py-2">
                {code.output}
              </pre>
            )}
          </div>
        )}
        {shot && !full && (
          <button
            type="button"
            onClick={() => onOpenShot(step.key)}
            aria-label={t.run.enlarge(label)}
            className="block cursor-zoom-in rounded-lg outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            <img
              src={screenshotUrl(run, shot, 400)}
              alt=""
              width={200}
              height={125}
              loading="lazy"
              decoding="async"
              className="aspect-[16/10] w-50 rounded-lg border bg-muted object-cover transition-opacity hover:opacity-85"
            />
          </button>
        )}
      </TraceLineContent>
    </Collapsible>
  )
}

/** A non-interactive line with an icon: a runtime note, a wait, or the work's result. */
export function PlainLine({
  icon,
  children,
  className,
}: {
  icon: ReactNode
  children: ReactNode
  className?: string
}) {
  return (
    <div className="flex min-w-0 arrive-line items-center gap-3">
      <TraceLine className={cn("min-h-7", className)}>
        <TraceIcon>{icon}</TraceIcon>
        <TraceTitle className="whitespace-normal">{children}</TraceTitle>
      </TraceLine>
    </div>
  )
}

/** What the agent said, then a plan step it finished or its question to the main agent, with the answer below. */
export function PlanLine({ step, waiting }: { step: Step; waiting: boolean }) {
  const { args } = stepTool(step)
  const answer = step.action?.answer
  return (
    <>
      {step.thought && (
        <Markdown
          text={step.thought}
          className="arrive-line pt-2 pb-1 text-sm leading-6 first:pt-0"
        />
      )}
      {step.finished ? (
        <PlainLine icon={<CheckCircleIcon />} className="text-foreground">
          {step.finished.join("、")}
        </PlainLine>
      ) : (
        <PlainLine
          icon={
            <span className="swap">
              <SpinnerIcon
                className="size-4"
                data-hidden={waiting ? undefined : ""}
              />
              <QuestionIcon
                className="size-4"
                data-hidden={waiting ? "" : undefined}
              />
            </span>
          }
          className="text-foreground"
        >
          {String(args.question ?? "")}
        </PlainLine>
      )}
      {!step.finished && answer && (
        <Markdown
          text={answer}
          className="ml-6 arrive-line pb-1 text-sm leading-6 text-muted-foreground"
        />
      )}
    </>
  )
}

/** Consecutive steps, folded once done into one summary line. Steps seen in progress stay open, since folding them
 * would pull away what is being read. */
export function PhaseLine({
  phase,
  icon: Icon,
  current,
  lines,
}: {
  phase: Phase
  icon: ComponentType<SVGProps<SVGSVGElement>> // the computer, or code
  current: boolean // the group is in progress
  lines: ReactNode[]
}) {
  const [chosen, setChosen] = useState<boolean | null>(null)
  const [seen, setSeen] = useState(current)
  if (current && !seen) setSeen(true)
  const calls = phase.entries.flatMap((entry) =>
    entry.kind === "step" ? [stepTool(entry.step)] : []
  )
  return (
    <>
      {phase.said && (
        <Markdown
          text={phase.said}
          className="arrive-line pt-2 pb-1 text-sm leading-6 first:pt-0"
        />
      )}
      <TraceCollapsible
        open={chosen ?? (current || seen)}
        onOpenChange={setChosen}
        className="arrive-line"
      >
        {!current && (
          <TraceCollapsibleTrigger className="arrive-line">
            <TraceLine className="min-h-7">
              <TraceIcon>
                <Icon />
              </TraceIcon>
              <TraceTitle>{describeActions(calls)}</TraceTitle>
            </TraceLine>
          </TraceCollapsibleTrigger>
        )}
        {/* In progress, the steps sit among the work's other lines. */}
        <TraceCollapsibleContent
          className={cn("space-y-0.5", current && "my-0 ml-0 border-l-0 pl-0")}
        >
          {lines}
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </>
  )
}
