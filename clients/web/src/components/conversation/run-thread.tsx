import {
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react"
import { RememberedChip } from "@/components/memory/lines"
import { cn } from "cn"

import { Button } from "@/components/ui/button"
import { Skeleton } from "@/components/ui/skeleton"
import { useCopy } from "@/hooks/use-copy"
import {
  desktopFor,
  userSince,
  type DesktopStatus,
  type Pending,
  type Status,
} from "@/lib/api"
import { sentWith } from "@/lib/attachments"
import { useNow } from "@/hooks/use-now"
import {
  formatDuration,
  modelName,
  hostOf,
  problemReport,
  type Problem,
} from "@/lib/format"
import { useT } from "@/lib/i18n"
import { NO_SEARCH, type DraftSearch } from "@/lib/events"
import {
  citedMemories,
  openQuestion,
  runningTask,
  unlogged,
  type Item,
  type Task,
  type Thread,
} from "@/lib/thread"
import {
  CheckIcon,
  ChevronRightIcon,
  CopyIcon,
  NoSignIcon,
} from "@/components/icons"
import {
  Commentary,
  Reply,
  ThinkingRow,
  UserMessage,
} from "@/components/conversation/messages"
import { Searched } from "@/components/conversation/searched"
import { FoundSites } from "@/components/favicon"
import { TaskGroup } from "@/components/conversation/task-group"
import { AgentsGroup } from "@/components/conversation/agents-group"
import { QuestionCard } from "@/components/conversation/question-card"
import { PlainLine, skippedReason } from "@/components/conversation/steps"

/** Show a readable failure; keep the code and exception in the copyable report. */
function Failure({ problem, at }: { problem: Problem; at: number | null }) {
  const t = useT()
  const { copied, manual, copy } = useCopy()
  const errors: Record<string, string> = t.run.errors
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-x-1 text-sm leading-6">
        <p className="text-destructive">
          {errors[problem.code] ?? errors["E-UNKNOWN"]}
        </p>
        <Button
          variant="ghost"
          size="xs"
          className="font-normal text-muted-foreground"
          onClick={() =>
            copy(
              problemReport(
                problem,
                at === null ? new Date() : new Date(at * 1000)
              )
            )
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
      </div>
      {manual && (
        <pre className="max-w-full overflow-x-auto rounded-md bg-muted px-3 py-2 font-mono text-xs leading-4 select-all">
          {manual}
        </pre>
      )}
    </div>
  )
}

// A letter, digit or symbol. A reply being written draws nothing until it has one.
const WORD = /[\p{L}\p{N}\p{So}]/u

// For a conversation rendered only from its log.
const NONE: ReadonlySet<number> = new Set()
// How long the work waits to fold once it may, in ms.
const FOLD_DELAY = 500
const NO_DESKTOPS: readonly DesktopStatus[] = []
const NO_MESSAGES: Pending[] = []
// Rows from tool calls, which the worked line counts as work.
const WORK: ReadonlySet<Item["kind"]> = new Set([
  "task",
  "agents",
  "held",
  "commentary",
  "search",
])

// Line widths for a loading reply's paragraphs. A turn draws three; an opening conversation fills the view with them.
const REPLY_LINES = [
  ["w-full", "w-11/12", "w-full", "w-3/4"],
  ["w-full", "w-5/6", "w-2/5"],
  ["w-11/12", "w-1/2"],
  ["w-full", "w-11/12", "w-full", "w-5/6", "w-1/3"],
  ["w-full", "w-11/12", "w-full", "w-1/2"],
  ["w-5/6", "w-full", "w-full", "w-2/3"],
]

/** A delayed loading placeholder, laid out like a turn and mounted apart so the real turn gets its own entrance. */
export function TurnSkeleton({ long = false }: { long?: boolean }) {
  const t = useT()
  // A paragraph averages 98px with its gap.
  const paragraphs = long ? Math.ceil(window.innerHeight / 98) : 3
  return (
    // Marked as a turn start, like a real turn (run-view.tsx places it). When a conversation opens, it fills the rest
    // of the view and no more, so nothing scrolls.
    <div
      role="status"
      data-turn
      className={cn(
        "animate-in delay-300 duration-200 ease-(--ease-out) fill-mode-both fade-in",
        long && "-mb-10 h-0 grow overflow-hidden"
      )}
    >
      <span className="sr-only">{t.common.loading}</span>
      <div className="space-y-6 motion-safe:animate-pulse">
        <div className="flex flex-col items-end gap-1">
          <Skeleton className="h-11 w-2/5 rounded-3xl" />
          <div className="h-7" />
        </div>
        {/* Spaced as Markdown spaces a reply. */}
        <div className="space-y-2.5">
          {Array.from({ length: paragraphs }, (_, paragraph) => (
            <div key={paragraph}>
              {REPLY_LINES[paragraph % REPLY_LINES.length].map(
                (width, line) => (
                  <div key={line} className="flex h-6 items-center">
                    <Skeleton className={cn("h-3.5", width)} />
                  </div>
                )
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  )
}

/** How long a session has worked, above its work. Once the final reply comes, the work folds under it (`fold`). It
 * stays one element, so nothing moves when it switches, and its own component, so its clock re-renders only itself.
 * It shows once the work folds, or once a session with work ends without a final reply (`shown`). */
function WorkedLine({
  shown,
  started,
  until,
  fold,
  open,
  onOpen,
}: {
  shown: boolean
  started: number
  until: number | null // when the session ended; null while it counts
  fold: boolean
  open: boolean
  onOpen: (open: boolean) => void
}) {
  const t = useT()
  const now = useNow(until === null)
  return (
    <div
      inert={!shown}
      data-gone={shown ? undefined : ""}
      data-fold={fold || undefined}
      // With the fold it takes the first row's place at once and fades in over it (WorkFold), rather than growing.
      className="mb-0 grid grid-rows-[1fr] transition-[grid-template-rows,opacity] duration-300 ease-(--ease-out) data-fold:transition-opacity data-gone:grid-rows-[0fr] data-gone:opacity-0 motion-reduce:transition-none in-data-settled:starting:grid-rows-[0fr] in-data-settled:starting:opacity-0"
    >
      <div className="min-h-0 overflow-hidden">
        <div className="pb-6">
          <button
            type="button"
            disabled={!fold}
            aria-expanded={fold ? open : undefined}
            onClick={() => onOpen(!open)}
            className={cn(
              "flex w-full items-center gap-1 border-b border-border pb-2 text-left text-sm leading-6 text-muted-foreground tabular-nums transition-colors duration-300 ease-(--ease-out) outline-none",
              fold && "hover:text-foreground focus-visible:text-foreground"
            )}
          >
            {t.run.workedFor(formatDuration((until ?? now) - started))}
            {fold && (
              <ChevronRightIcon
                aria-hidden
                className={cn(
                  "size-3.5 shrink-0 transition-[rotate,opacity] duration-250 ease-(--ease-out) motion-reduce:transition-none in-data-settled:starting:opacity-0",
                  open && "rotate-90"
                )}
              />
            )}
          </button>
        </div>
      </div>
    </div>
  )
}

/** The work before a session's final reply, under its worked line. Its re-rendered rows skip their entrance for the
 * first frame (index.css data-refolded). The gap is inside the fold, so when shut it takes no space. */
function WorkFold({ open, children }: { open: boolean; children: ReactNode }) {
  const [fresh, setFresh] = useState(true)
  const fold = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const frame = requestAnimationFrame(() => setFresh(false))
    return () => cancelAnimationFrame(frame)
  }, [])
  // Folding live, the work starts where it was, its first row under the worked line, and slides up as it shuts.
  useLayoutEffect(() => {
    const node = fold.current
    const line = node?.previousElementSibling
    const first = node?.querySelector("[data-refolded] > *")
    if (!node || !line || !first || !node.closest("[data-settled]")) return
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) return
    const rest = parseFloat(getComputedStyle(node).marginTop)
    const from =
      rest +
      line.getBoundingClientRect().top -
      first.getBoundingClientRect().top
    const slide = node.animate(
      [{ marginTop: `${from}px` }, { marginTop: `${rest}px` }],
      { duration: 300, easing: "cubic-bezier(0.23, 1, 0.32, 1)" }
    )
    // Run again (as in development), it measures afresh.
    return () => slide.cancel()
  }, [])
  return (
    <div
      ref={fold}
      inert={!open}
      data-open={open || undefined}
      className="-mt-6 grid grid-rows-[0fr] opacity-0 transition-[grid-template-rows,opacity] duration-300 ease-(--ease-out) motion-reduce:transition-none in-data-settled:starting:grid-rows-[1fr] in-data-settled:starting:opacity-100 data-open:grid-rows-[1fr] data-open:opacity-100"
    >
      {/* Room for a focus ring, since the fold clips. */}
      <div className="-mx-1 min-h-0 overflow-hidden px-1">
        <div data-refolded={fresh || undefined} className="space-y-6 pt-6">
          {children}
        </div>
      </div>
    </div>
  )
}

/** Messages and replies in order, delegated work grouped at its end, and active work last. */
export function RunThread({
  run,
  thread,
  sent = null,
  dropped = false,
  latest = false,
  visible = true,
  loaded,
  active,
  error,
  desktops = NO_DESKTOPS,
  models,
  approving,
  takingOver = false,
  draft = "",
  answering = false,
  search = NO_SEARCH,
  steering = NO_MESSAGES,
  sentMessage,
  streamed = NONE,
  onOpenShot,
  onOpenLive,
  onReply,
  nextAnswer = null,
  answersQuestion = false,
}: {
  run: string
  thread: Thread
  sent?: string | null // shown with the thinking row until the log arrives
  dropped?: boolean // its log stream is waiting to reconnect
  latest?: boolean // the conversation's last run, whose last reply keeps its buttons
  visible?: boolean // hidden until all the conversation's runs have loaded
  loaded: boolean
  active: boolean
  error: string | null
  desktops?: readonly DesktopStatus[]
  models?: Status["models"]
  approving: string | null // what the step waiting for approval will do (the composer asks)
  takingOver?: boolean // the composer asks the user to take over the desktop
  draft?: string // the reply being written, not logged yet
  steering?: Pending[] // shown at once until the log has them
  sentMessage?: string | null // null for the opening goal
  answering?: boolean // the model marked the reply it is writing as final from the start
  search?: DraftSearch // the web searches of the reply being written
  streamed?: ReadonlySet<number> // logged replies this page saw streaming, by their model event's position
  onOpenShot: (step: string) => void
  onOpenLive: () => void
  onReply: (text: string) => Promise<boolean>
  nextAnswer?: string | null // the answer to this run's open question, which began the next run
  answersQuestion?: boolean // this run began with an answer to the previous run's question, which shows it
}) {
  const t = useT()
  // Kept here because a group in progress renders apart from finished ones, and again among them once done.
  const [opened, setOpened] = useState<ReadonlySet<string>>(new Set())
  const [workOpen, setWorkOpen] = useState(false)
  // Whether the work was folded at the last render; null before the first.
  const [folded, setFolded] = useState<boolean | null>(null)
  // The work folds a moment after it may (`late`), so the reply's first words or last line settle first.
  const [foldable, setFoldable] = useState(false)
  const [late, setLate] = useState(false)
  useEffect(() => {
    if (!foldable || late) return
    const timer = window.setTimeout(() => setLate(true), FOLD_DELAY)
    return () => window.clearTimeout(timer)
  }, [foldable, late])
  const open = (key: string, open: boolean) =>
    setOpened((was) => {
      const now = new Set(was)
      if (open) now.add(key)
      else now.delete(key)
      return now
    })
  // Each group in progress where it was handed over, among what was said meanwhile.
  const working = active
    ? thread.items.filter(
        (item): item is Extract<Item, { kind: "task" | "agents" }> =>
          (item.kind === "task" && item.task.outcome === "running") ||
          (item.kind === "agents" &&
            item.tasks.some((task) => task.outcome === "running"))
      )
    : []
  // The task on the computer, which desktop turns and step approvals refer to.
  const underWay = active ? runningTask(thread) : null
  const onComputer = underWay?.agent === "computer" ? underWay : null
  // Settles a moment after the conversation is first shown; from then on new content rises into place (index.css).
  const goal = thread.goal ?? sent
  const shown = goal !== null
  const [settled, setSettled] = useState(false)
  useEffect(() => {
    if (!shown || !visible || settled) return
    const timer = window.setTimeout(() => setSettled(true), 400)
    return () => window.clearTimeout(timer)
  }, [shown, visible, settled])
  const searched = search.searching || search.searches.length > 0
  // The sites this turn's web searches found, logged and being written: only theirs get icons.
  const found = useMemo(
    () =>
      new Set(
        [
          ...thread.items.flatMap((item) =>
            item.kind === "search" ? item.sources : []
          ),
          ...search.sources,
        ].flatMap(({ url }) => hostOf(url) ?? [])
      ),
    [thread.items, search.sources]
  )
  // Markup alone (##, -) renders nothing, and the thinking row would fold shut over a blank.
  const words = WORD.test(draft) ? draft : ""
  // The reply marked final from its start, by position among those streamed here. The work before it folds then.
  const [answered, setAnswered] = useState<number | null>(null)
  if (answering && words && answered !== streamed.size)
    setAnswered(streamed.size)
  const end = thread.end
  const interrupted = loaded && !active && !end
  // Why the main agent itself failed, logged as a code with the run's end. If the runtime died, it is known only while
  // the runtime remembers it.
  const failure: Problem | null =
    end?.stop_reason === "error" || (interrupted && error)
      ? {
          code: end?.error_code ?? "E-UNKNOWN",
          detail: end?.error ?? error ?? "",
          run,
        }
      : null

  if (!shown) return loaded ? null : <TurnSkeleton />

  const items = thread.items
  const sending = unlogged(thread, steering)
  const lastReply = items.findLast((item) => item.kind === "reply")
  const taskGroup = (
    task: Task,
    full: boolean,
    onFull: (full: boolean) => void
  ) => {
    // The computer this task uses, which may not be the tab shown.
    const on = task.record ? desktopFor({ desktops }, [task.record]) : null
    return (
      <TaskGroup
        key={task.key}
        task={task}
        run={run}
        active={active}
        last={thread.last}
        approving={task === onComputer ? approving : null}
        takingOver={task === onComputer && takingOver}
        userSince={userSince(on)}
        disconnected={on !== null && !on.computer.connected}
        full={full}
        onFull={onFull}
        onOpenShot={onOpenShot}
        onOpenLive={onOpenLive}
      />
    )
  }
  const group = (item: Extract<Item, { kind: "task" | "agents" }>) =>
    item.kind === "task" ? (
      // A lone agent gets its own line, as each of several does.
      taskGroup(item.task, opened.has(item.key), (full) => open(item.key, full))
    ) : (
      <AgentsGroup
        key={item.key}
        tasks={item.tasks}
        run={run}
        active={active}
        last={thread.last}
        full={opened.has(item.key)}
        onFull={(full) => open(item.key, full)}
        opened={(key) => opened.has(`agent-${key}`)}
        onOpen={(key, full) => open(`agent-${key}`, full)}
        onOpenLive={onOpenLive}
        task={taskGroup}
      />
    )

  // A draft and its logged reply share a key so reveal state survives; later replies get their own.
  const written = [...streamed].sort((a, b) => a - b)
  // A flag, not the text, so the rows above don't re-render on every frame of the reply.
  const writing = !!words
  // As the reply it goes with, so a search row stays the same element once logged.
  const keyOf = (item: Item) =>
    item.kind === "search" && streamed.has(item.at)
      ? `written-${written.indexOf(item.at)}-search`
      : item.key
  // The final reply: the last one once the session ends with a reply. While no task works, the one marked final from
  // its start, as long as nothing came after it.
  const answer =
    answered === null
      ? -1
      : items.findIndex(
          (item) =>
            item.kind === "reply" &&
            streamed.has(item.at) &&
            written.indexOf(item.at) === answered
        )
  // An unanswered question stays in view, so nothing folds.
  const final =
    latest && openQuestion(thread)
      ? -1
      : end?.stop_reason === "replied" && lastReply
        ? items.indexOf(lastReply)
        : working.length > 0
          ? -1
          : answering && words
            ? items.length
            : answer >= 0 && answer === items.length - 1
              ? answer
              : -1
  // The work rows before the final reply, or so far. Replies and messages alone are not work.
  const work = items.filter(
    (item, index) => WORK.has(item.kind) && (final < 0 || index < final)
  )
  // The key the search row of the reply being written keeps once logged (keyOf).
  const searchKey = `written-${written.length}-search`
  const withSearch = searched && final === items.length
  // A single row already reads as a summary, so it stays as it is.
  const mayFold =
    work.length + (withSearch ? 1 : 0) > 1 &&
    ((final > 0 && work.length > 0) || withSearch)
  if (mayFold !== foldable) {
    setFoldable(mayFold)
    if (!mayFold) setLate(false)
  }
  // Before the conversation settles, what is already done folds at once.
  if (mayFold && !settled && !late) setLate(true)
  const fold = mayFold && late
  const foldsSearch = fold && withSearch
  // A lone search folds away once the final reply comes, as the reply cites its sources; unless the user has it open.
  const lone =
    final >= 0 &&
    work.length + (withSearch ? 1 : 0) === 1 &&
    (withSearch || work[0].kind === "search")
      ? withSearch
        ? searchKey
        : keyOf(work[0])
      : null
  const searchGone = (key: string) => key === lone && !opened.has(key)
  // The searches of the reply being written, above its words, as logged. Part of the work its final reply folds.
  const searchRow = searched ? (
    <Searched
      key={searchKey}
      searching={search.searching}
      queries={search.searches.filter(Boolean)}
      sources={search.sources}
      open={opened.has(searchKey)}
      onOpen={(now) => open(searchKey, now)}
      gone={searchGone(searchKey)}
    />
  ) : null
  const rows = items.map((item) => {
    switch (item.kind) {
      case "message":
        return (
          <UserMessage
            key={item.id}
            text={item.text}
            time={item.time}
            sentHere={sentMessage === item.id}
            computers={item.computers}
          />
        )
      case "reply":
        return (
          <Reply
            key={
              streamed.has(item.at)
                ? `written-${written.indexOf(item.at)}`
                : item.key
            }
            text={item.text}
            time={item.time}
            // Usage across all agents, logged when the run ends.
            about={
              end && item === lastReply
                ? {
                    cost: end.cost,
                    agents: end.agents.map((each) => ({
                      ...each,
                      name: modelName(each.model, models),
                    })),
                    took:
                      thread.started === null
                        ? undefined
                        : end.time - thread.started,
                    cited: citedMemories(thread),
                  }
                : undefined
            }
            pinned={latest && !writing && item === lastReply}
            rise={!streamed.has(item.at)}
            reveal={streamed.has(item.at)}
          />
        )
      case "commentary":
        return streamed.has(item.at) ? (
          <Reply
            key={`written-${written.indexOf(item.at)}`}
            text={item.text}
            rise={false}
            actions={false}
          />
        ) : (
          <Commentary key={item.key} text={item.text} />
        )
      case "task":
      case "agents":
        return group(item)
      case "held":
        return (
          <PlainLine
            key={item.key}
            icon={<NoSignIcon />}
            className="text-muted-foreground"
          >
            {skippedReason(item.reason, item.result, t)}
          </PlainLine>
        )
      case "memory":
        return (
          <RememberedChip
            key={item.key}
            memories={item.memories}
            updated={item.updated}
          />
        )
      case "question":
        return (
          <QuestionCard
            key={item.key}
            question={item.question}
            options={item.options}
            multiple={item.multiple}
            // Answered if a later run began with the answer. A sent message counts before the log has it.
            answered={item.answered || !latest || sending.length > 0}
            answer={
              item.answer?.text ??
              (item.answered ? null : (nextAnswer ?? sending[0]?.text ?? null))
            }
            onReply={onReply}
          />
        )
      case "search": {
        const key = keyOf(item)
        return (
          <Searched
            key={key}
            queries={item.queries}
            sources={item.sources}
            open={opened.has(key)}
            onOpen={(now) => open(key, now)}
            gone={searchGone(key)}
          />
        )
      }
      case "note":
        return (
          <p
            key={item.key}
            className="arrive text-sm leading-6 whitespace-pre-wrap text-muted-foreground"
          >
            {item.text}
          </p>
        )
      default:
        return item satisfies never // a new row kind won't compile until it is rendered here
    }
  })
  // The work folds open if the user has something in it open, so what they are reading stays in view.
  if (fold !== folded) {
    setFolded(fold)
    if (
      folded === false &&
      (work.some((item) => opened.has(keyOf(item))) ||
        (foldsSearch && opened.has(searchKey)))
    )
      setWorkOpen(true)
  }
  // Commentary that only comes with a question isn't work to account for.
  const onlyAsked =
    !fold &&
    items.some((item) => item.kind === "question") &&
    work.every((item) => item.kind === "commentary")
  const worked = (work.length > 0 || searched) && !onlyAsked
  // In one list with the rows, so a reply keeps its key from draft to logged.
  const all = [
    // Over the work once it folds under the final reply, or once the session ends without one; nothing counts before.
    thread.started !== null ? (
      <WorkedLine
        key="worked"
        shown={fold || (worked && !active && final < 0)}
        started={thread.started}
        until={end?.time ?? (active ? null : (thread.last ?? thread.started))}
        fold={fold}
        open={workOpen}
        onOpen={setWorkOpen}
      />
    ) : null,
    ...(fold
      ? [
          // One list, so the search row stays the same element once logged.
          <WorkFold key="work" open={workOpen}>
            {[...rows.slice(0, final), foldsSearch ? searchRow : null]}
          </WorkFold>,
          ...rows.slice(final),
        ]
      : rows),
    foldsSearch ? null : searchRow,
    // In the place it keeps once logged. The trailing line break is trimmed, as the logged reply drops it
    // (lib/thread.ts).
    words ? (
      <Reply
        key={`written-${written.length}`}
        text={words.trimEnd()}
        writing
        actions={false}
      />
    ) : null,
    // After the reply being written, since the agent reads them next, with the key they will have once logged.
    ...sending
      .filter((_, index) => !(index === 0 && openQuestion(thread)))
      .map((message) => (
        <UserMessage
          key={message.id}
          text={message.text}
          sentHere={sentMessage === message.id}
        />
      )),
    // The thinking row folds in place rather than unmounting, so nothing above moves. It is kept for a just-sent
    // message whose run the status may not list yet, or it would blink out and back.
    active || sent !== null ? (
      <ThinkingRow
        key="thinking"
        replaced={!!words}
        compacting={thread.compacting}
        shown={
          thread.goal === null
            ? !dropped
            : thread.thinking && !words && !search.searching
        }
      />
    ) : null,
  ]

  return (
    // The turn start, which the conversation places at the top of its view.
    <div
      data-turn
      data-run={run}
      // An answer to the previous run's question reads as its continuation, with the gap within a turn.
      className={cn("space-y-6", answersQuestion && "-mt-4")}
      data-settled={settled || undefined}
    >
      {answersQuestion ? null : (
        <UserMessage
          text={goal!}
          time={thread.started ?? undefined}
          sentHere={sentMessage === null}
          run={run}
          // Until its log arrives, mentioned computers are matched by name.
          computers={thread.goal === null ? undefined : thread.computers}
          // Until its log arrives, the attachments sent from this page.
          attachments={
            thread.goal === null ? sentWith(run) : thread.attachments
          }
        />
      )}

      <FoundSites value={found}>{all}</FoundSites>

      {failure && <Failure problem={failure} at={thread.last} />}
    </div>
  )
}
