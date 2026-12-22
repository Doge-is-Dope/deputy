// Build chat items from run events, grouping each delegated task with its steps and result.

import type {
  ActionEvent,
  EndEvent,
  ModelEvent,
  NoteEvent,
  Outcome,
  Pending,
  RunEvent,
} from "@/lib/api"
import { describeAction, formatDuration } from "@/lib/format"
import { t } from "@/lib/i18n"
import type { Messages } from "@/locales/zh-Hant"
import type { Remembered } from "@/lib/memory"

export type Step = {
  key: string
  thought: string
  call?: ModelEvent["tool_calls"][number] // known before its result arrives
  action?: ActionEvent
  finished?: string[] // finish_step only: titles of the plan steps it marks done
  // Set when the step needed approval (middleware/approvals.py). `reviewed`: auto review has checked it. `by` is
  // "auto" for auto review, whose reason is the `note`.
  approval?: {
    id: string
    autoReview?: boolean
    reviewed?: boolean
    outcome?: Outcome
    by?: string
    note?: string
  }
}

/** A task's history: its steps, with the runtime's notes and the user's turns at the desktop in between. */
export type TaskEntry =
  | { kind: "step"; key: string; step: Step }
  | { kind: "note"; key: string; text: string }
  // The user had the desktop, from the userControl note to controlReturned. `seconds` is the runtime's count, null
  // while waiting or if the task ended first. Keyed by position, which the page knows before the log (`waitingFor`).
  | { kind: "control"; key: string; seconds: number | null }
  // The desktop was gone, from the disconnected note to reconnected (null seconds while gone). A gone note means the
  // agent gave up, which ends the task.
  | { kind: "offline"; key: string; seconds: number | null; gaveUp?: true }
  // A rule the user taught, given to the task at hand-over (memoryUsed note).
  | { kind: "memory"; key: string; id: string; text: string }

/** Work handed to the computer agent or the coding agent. */
export type Task = {
  key: string
  agent: string
  brief: string
  title: string // chosen by the main agent
  record: string | null // its own log, as the computer's status names it; null until it starts
  started: number
  ended: number | null // null while it runs
  outcome: "running" | "done" | "stopped" | "failed"
  entries: TaskEntry[]
  result: string
  // Time waiting for an approval or the desktop. `waitingSince`: when the current wait began; null when not waiting.
  waited: number
  waitingSince: number | null
}

export type Item =
  // Placed under the words the main agent handed it over with.
  | { kind: "task"; key: string; task: Task }
  // Tasks handed over in one main-agent turn, as one row (groupAgents). Keyed by the first task, whose item it grows
  // out of.
  | { kind: "agents"; key: string; tasks: Task[] }
  // Work the runtime turned away before it started.
  | {
      kind: "held"
      key: string
      agent: string
      brief: string
      reason: NonNullable<ActionEvent["reason"]>
      result: string
    }
  // Text alongside a tool call: commentary, not the answer, since the agent keeps going. It stays where it was said,
  // as it may cover several agents. `at`: its model event's index.
  | {
      kind: "commentary"
      key: string
      text: string
      time: number
      at: number
    }
  | { kind: "note"; key: string; text: string }
  // The web searches a main agent's reply ran, before its words: their queries and the pages they found. `at`: its
  // model event's index.
  | {
      kind: "search"
      key: string
      queries: string[]
      sources: { url: string; title: string }[]
      at: number
    }
  // A steering message, placed where an agent first read it.
  | {
      kind: "message"
      key: string
      id: string
      text: string
      time: number
      computers: string[] // saved computers it names, by id
    }
  // Placed where it was said; the main agent may reply often while tasks work.
  | { kind: "reply"; key: string; text: string; time: number; at: number }
  // Rules saved with remember in one model response, placed before what it said next. `updated`: one replaced a rule.
  | { kind: "memory"; key: string; memories: Remembered[]; updated: boolean }
  // Open until the user's next message or another question.
  | {
      kind: "question"
      key: string
      question: string
      options: QuestionOption[]
      multiple: boolean
      suggestion: string // shown in the empty message box
      time: number // only messages sent after this answer it
      answered: boolean
      answer: { id: string; text: string } | null
    }

/** The recommended option comes first (tools/ask_user.py). */
export type QuestionOption = { label: string; reason: string }

/** A plan step as the runtime last showed it (agent/plan.py). */
export type PlanStep = {
  content: string
  status: "pending" | "in_progress" | "completed"
}

/** The latest plan, and `at`, the index of the event that showed it. */
export type Plan = { steps: PlanStep[]; at: number }

/** Compares content: each rebuild of the thread (every word of a reply) makes a new plan object. */
export const samePlan = (a: Plan | null, b: Plan | null) =>
  a === b ||
  (a !== null &&
    b !== null &&
    a.at === b.at &&
    a.steps.length === b.steps.length &&
    a.steps.every(
      (step, index) =>
        step.content === b.steps[index].content &&
        step.status === b.steps[index].status
    ))

// `key` is its step's: an unchanged screen is the same file, so steps can share a name.
export type Shot = { key: string; name: string; label: string }

export type Thread = {
  goal: string | null
  computers: string[] // saved computers the goal names, by id
  // The first message's files, stored with its first log.
  attachments: { file: string; name: string }[]
  // In display order; a task sits where it was handed over.
  items: Item[]
  end: EndEvent | null
  started: number | null
  sent: number | null
  last: number | null
  screenshots: Shot[]
  // The main agent owes an answer since the user's latest message or a task's end.
  thinking: boolean
  // It is summarizing the conversation before its next model call.
  compacting: boolean
  plan: Plan | null
  // Every task by key, whether shown alone or in a row.
  tasks: Map<string, Task>
}

// The main agent's tools for handing work to an agent and for messaging a running task (tools/tasks.py).
const START_TASK = "start_task"
const TELL_TASK = "tell_task"
const ASK_USER = "ask_user"
const FINISH_STEP = "finish_step"
const ASK = "ask"
const REMEMBER = "remember"
const CREATE_COMPUTER = "create_linux_computer"
// remember's result on a save (runtime memory/tools.py); the id is the last word.
const REMEMBERED = /^Remembered as (\S+?)\.?$/

function note(event: NoteEvent, messages: Messages): string {
  const { code, data, text } = event
  const { notes } = messages
  switch (code) {
    case "userControl":
      return notes.userControl
    case "controlReturned":
      return data?.seconds === undefined
        ? text
        : notes.controlReturned(formatDuration(data.seconds, messages))
    case "interrupted":
      return data?.tool === undefined ? text : notes.interrupted(data.tool)
    case "stuck":
      return data?.count === undefined ? text : notes.stuck(String(data.count))
    case "declined":
      return data?.count === undefined
        ? text
        : notes.declined(String(data.count))
    case "gone":
      return data?.seconds === undefined
        ? text
        : notes.gone(formatDuration(data.seconds, messages))
    case "unusable":
      return notes.unusable
    case "runnerUnusable":
      return notes.runnerUnusable
    default:
      return text
  }
}

/** Sent messages not in the log yet. The log has one once the main agent reads it, though it stays pending until a
 * task does. Only these can answer a question. */
export const unlogged = (thread: Thread, sent: Pending[]) =>
  sent.filter(
    (message) =>
      !thread.items.some(
        (item) =>
          (item.kind === "message" && item.id === message.id) ||
          (item.kind === "question" && item.answer?.id === message.id)
      )
  )

export const openQuestion = (thread: Thread) =>
  thread.items.findLast(
    (item): item is Extract<Item, { kind: "question" }> =>
      item.kind === "question" && !item.answered
  )

function optionsOf(value: unknown): QuestionOption[] {
  if (!Array.isArray(value)) return []
  return value.flatMap((option) =>
    typeof option?.label === "string"
      ? [{ label: option.label, reason: String(option.reason ?? "") }]
      : []
  )
}

export function buildThread(events: RunEvent[], messages = t()): Thread {
  const thread: Thread = {
    goal: null,
    computers: [],
    attachments: [],
    items: [],
    end: null,
    started: events[0]?.time ?? null,
    sent: null,
    last: events.at(-1)?.time ?? null,
    screenshots: [],
    thinking: false,
    compacting: false,
    plan: null,
    tasks: new Map(),
  }
  // Sort position: the event's index. A task sorts just after the words it was handed over with.
  const order = new Map<string, number>()
  const add = (item: Item, at: number) => {
    thread.items.push(item)
    order.set(item.key, at)
  }
  // Running tasks by the id their events carry in `task`.
  const running = new Map<string, Task>()
  // Tasks handed over whose start the log hasn't confirmed yet, oldest first.
  const handing: Extract<Item, { kind: "task" }>[] = []
  const open = new Map<Task, Step | null>()
  // A wait for the user runs from `time` until the task resumes. It counts as the runtime's `seconds` when given,
  // else as the time since it began.
  const wait = (work: Task, time: number) => {
    work.waitingSince ??= time
  }
  const resume = (work: Task, time: number, seconds?: number) => {
    const since = work.waitingSince
    work.waitingSince = null
    if (seconds !== undefined)
      work.waited += Math.min(seconds, Math.max(0, time - work.started))
    else if (since !== null) work.waited += Math.max(0, time - since)
  }
  // Stays open (null seconds) until the desktop is back.
  const control = (work: Task, seconds: number | null) => {
    const lines = work.entries.filter((entry) => entry.kind === "control")
    const last = lines.at(-1)
    if (last?.kind === "control" && last.seconds === null)
      last.seconds = seconds
    else
      work.entries.push({
        kind: "control",
        key: `control-${lines.length}`,
        seconds,
      })
  }
  // Stays open until the desktop comes back or the agent gives up.
  const offline = (
    work: Task,
    key: string,
    seconds: number | null,
    gaveUp = false
  ) => {
    const last = work.entries.findLast((entry) => entry.kind === "offline")
    const ended = gaveUp ? { gaveUp: true as const } : {}
    if (seconds !== null && last?.kind === "offline" && last.seconds === null)
      Object.assign(last, { seconds, ...ended })
    else work.entries.push({ kind: "offline", key, seconds, ...ended })
  }
  const end = (work: Task | null, outcome: Task["outcome"], time: number) => {
    if (!work || work.outcome !== "running") return
    resume(work, time)
    work.outcome = outcome
    work.ended = time
    open.delete(work)
    for (const [id, each] of running) if (each === work) running.delete(id)
  }
  // Where each task was handed over; one turned away before starting stays there.
  const handedAt = new Map<string, number>()
  // In hand-over order, which sets each agent's place in its row (groupAgents).
  const made: Task[] = []
  const task = (
    key: string,
    time: number,
    agent: string,
    brief: string,
    title: string
  ): Task => {
    const created: Task = {
      key,
      agent,
      brief,
      title,
      record: null,
      started: time,
      ended: null,
      outcome: "running",
      entries: [],
      result: "",
      waited: 0,
      waitingSince: null,
    }
    made.push(created)
    return created
  }
  // The memory chip of the latest model response; the next response starts a new one.
  let remembered: Extract<Item, { kind: "memory" }> | null = null
  // Every step title any plan used is kept, so a step later dropped still has a name.
  let version = -1
  const titles = new Map<string, string>()
  const workOf = (event: RunEvent): Task | undefined =>
    event.task === undefined ? undefined : running.get(event.task)

  events.forEach((event, index) => {
    const key = String(index)
    if (event.type === "note" && event.code === "compacting") {
      thread.thinking = thread.compacting = true
      return
    }
    // Anything else from the main agent, or the run's end, follows the summary.
    if (event.type === "end" || ("agent" in event && event.agent === "main"))
      thread.compacting = false
    switch (event.type) {
      case "start":
        thread.goal = event.goal
        thread.computers = event.computers ?? []
        thread.sent = event.sent ?? event.time
        thread.thinking = true
        break
      case "task": {
        if (event.state === "started") {
          const at = handing.findIndex(
            (each) =>
              each.task.agent === event.agent && each.task.brief === event.brief
          )
          if (at < 0) {
            // No hand-over, as when a task's log is read alone (lib/logs.ts): its own row where it started.
            const handed = task(
              `task-${index}`,
              event.time,
              event.agent,
              event.brief,
              event.title
            )
            handed.record = event.record ?? null
            add({ kind: "task", key: handed.key, task: handed }, index)
            handedAt.set(handed.key, index)
            running.set(event.id, handed)
            break
          }
          const [started] = handing.splice(at, 1)
          started.task.started = event.time
          started.task.record = event.record ?? null
          running.set(event.id, started.task)
        } else {
          end(
            running.get(event.id) ?? null,
            event.state === "ended" ? "done" : event.state,
            event.time
          )
          thread.thinking = true // the runtime tells the main agent how it ended
        }
        break
      }
      case "note": {
        const work = workOf(event)
        if (event.code === "goal" || event.code === "takeoverRequested") {
          // The goal and takeover request have their own UI.
        } else if (work && event.code === "userControl") {
          wait(work, event.time)
          control(work, null)
        } else if (work && event.code === "controlReturned") {
          control(work, event.data?.seconds ?? null)
          resume(work, event.time, event.data?.seconds)
        } else if (work && event.code === "disconnected") {
          offline(work, key, null)
        } else if (work && event.code === "reconnected") {
          offline(work, key, event.data?.seconds ?? 0)
        } else if (work && event.code === "gone") {
          offline(work, key, event.data?.seconds ?? 0, true)
        } else if (work && event.code === "memoryUsed") {
          for (const [n, rule] of (event.data?.rules ?? []).entries())
            work.entries.push({
              kind: "memory",
              key: `${key}-${n}`,
              id: rule.id,
              text: rule.text,
            })
        } else if (work) {
          work.entries.push({ kind: "note", key, text: note(event, messages) })
        } else {
          add({ kind: "note", key, text: note(event, messages) }, index)
        }
        break
      }
      case "message": {
        const asked = openQuestion(thread)
        thread.thinking = true
        if (asked && event.sent > asked.time) {
          asked.answered = true
          asked.answer = { id: event.id, text: event.text }
          break
        }
        add(
          {
            kind: "message",
            key,
            id: event.id,
            text: event.text,
            time: event.time,
            computers: event.computers ?? [],
          },
          index
        )
        break
      }
      case "model": {
        if (event.agent === "main") {
          remembered = null
          // trim() would also strip the full-width spaces indenting a first paragraph, which streaming kept.
          const text = event.text.trimEnd()
          const queries = (event.searches ?? []).filter(Boolean)
          if (queries.length > 0)
            add(
              {
                kind: "search",
                key: `${key}-search`,
                queries,
                sources: event.sources ?? [],
                at: index,
              },
              index
            )
          event.tool_calls
            .filter((call) => call.name === START_TASK)
            .forEach((call, n) => {
              const started = task(
                n === 0 ? `task-${index}` : `task-${index}-${n}`,
                event.time,
                String(call.args.agent ?? ""),
                String(call.args.task ?? ""),
                String(call.args.title ?? "")
              )
              const item = {
                kind: "task" as const,
                key: started.key,
                task: started,
              }
              handing.push(item)
              // Just after the words it was handed over with, as a turned-away hand-over is below.
              add(item, index + 0.5)
              handedAt.set(started.key, index)
            })
          // Text with a tool call is commentary. Text alone is the reply.
          if (text && event.tool_calls.length > 0) {
            add(
              {
                kind: "commentary",
                key: `${key}-said`,
                text,
                time: event.time,
                at: index,
              },
              index
            )
          } else if (text) {
            add(
              {
                kind: "reply",
                key: `${key}-reply`,
                text,
                time: event.time,
                at: index,
              },
              index
            )
          }
          thread.thinking = event.tool_calls.length > 0
          break
        }
        const work = workOf(event)
        if (!work) break
        // No tool call: the work ends and its text is the result.
        if (event.tool_calls.length === 0) {
          if (event.text.trim()) work.result = event.text.trim()
          open.set(work, null)
          break
        }
        const call = event.tool_calls[0]
        const step: Step = {
          key,
          thought: event.text.trim(),
          call,
          ...(call.name === FINISH_STEP && {
            finished: (Array.isArray(call.args.steps)
              ? (call.args.steps as string[])
              : []
            ).map((id) => titles.get(id) ?? id),
          }),
        }
        work.entries.push({ kind: "step", key, step })
        open.set(work, step)
        // finish_step with a reply ends the work with it (runtime middleware/subagent.py).
        if (
          call.name === FINISH_STEP &&
          event.tool_calls.length === 1 &&
          typeof call.args.reply === "string" &&
          call.args.reply.trim()
        )
          work.result = call.args.reply.trim()
        break
      }
      case "action": {
        if (event.agent === "main") {
          // Messaging a task or asking the user also ends the main agent's turn (middleware/chat.py).
          if (
            (event.tool === TELL_TASK || event.tool === ASK_USER) &&
            event.status === "success"
          )
            thread.thinking = false
          if (event.tool === ASK_USER && event.status === "success") {
            // A new question replaces an unanswered one.
            thread.items = thread.items.filter(
              (item) => item.kind !== "question" || item.answered
            )
            const options = optionsOf(event.args.options)
            add(
              {
                kind: "question",
                key: `question-${event.id}`,
                question: String(event.args.question ?? ""),
                options,
                multiple: event.args.multiple === true && options.length > 0,
                suggestion: String(event.args.suggestion ?? ""),
                time: event.time,
                answered: false,
                answer: null,
              },
              index
            )
          }
          if (event.tool === CREATE_COMPUTER && event.computer)
            add(
              {
                kind: "note",
                key,
                text: messages.notes.computerCreated(event.computer.name),
              },
              index
            )
          const saved =
            event.tool === REMEMBER && event.status === "success"
              ? REMEMBERED.exec(event.result.trim())?.[1]
              : undefined
          // A refused save (no project, nothing to replace) adds nothing.
          if (saved) {
            const memory = { id: saved, text: String(event.args.rule ?? "") }
            const updated = Boolean(event.args.replaces)
            if (remembered) {
              remembered.memories.push(memory)
              remembered.updated ||= updated
            } else {
              remembered = {
                kind: "memory",
                key: `memory-${index}`,
                memories: [memory],
                updated,
              }
              add(remembered, index)
            }
          }
          if (event.tool !== START_TASK) break
          if (event.reason) {
            // Turned away before it started (e.g. another task had the computer). Found by agent and brief.
            const at = handing.findIndex(
              (each) =>
                each.task.agent === String(event.args.agent ?? "") &&
                each.task.brief === String(event.args.task ?? "")
            )
            if (at >= 0) {
              const [turned] = handing.splice(at, 1)
              const held: Item = {
                kind: "held",
                key: turned.key,
                agent: turned.task.agent,
                brief: turned.task.brief,
                reason: event.reason,
                result: event.result,
              }
              thread.items[thread.items.indexOf(turned)] = held
              order.set(
                held.key,
                (handedAt.get(turned.key) ?? Number(key)) + 0.5
              )
            }
          } else {
            // Handing work over ends the turn until the task ends or the user writes (middleware/chat.py).
            thread.thinking = false
          }
          break
        }
        const work = workOf(event)
        if (!work) break
        const step = open.get(work)
        let stepKey = key
        if (step && !step.action && step.call?.name === event.tool) {
          step.action = event
          stepKey = step.key
        } else {
          work.entries.push({
            kind: "step",
            key,
            step: { key, thought: "", action: event },
          })
        }
        open.set(work, null)
        if (event.screenshot) {
          thread.screenshots.push({
            key: stepKey,
            name: event.screenshot,
            label: `#${event.n} ${describeAction(event.tool, event.args, messages.actions).label}`,
          })
        }
        break
      }
      case "confirm": {
        const work = workOf(event)
        if (!work) break
        const step = open.get(work)
        if (step) {
          step.approval = { id: event.id, autoReview: event.auto_review }
          wait(work, event.time)
        }
        break
      }
      case "review": {
        const work = workOf(event)
        if (!work) break
        const step = open.get(work)
        if (step?.approval?.id === event.id) {
          step.approval.reviewed = true
          // An allowed step never waited for the user; otherwise the wait starts now.
          work.waitingSince = event.allow ? null : event.time
        }
        break
      }
      case "decision": {
        const work = workOf(event)
        if (!work) break
        const step = open.get(work)
        if (step?.approval?.id === event.id) {
          Object.assign(step.approval, {
            outcome: event.outcome,
            by: event.by,
            note: event.note,
          })
          resume(work, event.time)
        }
        break
      }
      case "end": {
        thread.end = event
        const outcome =
          event.stop_reason === "cancelled"
            ? "stopped"
            : event.stop_reason === "error"
              ? "failed"
              : "done"
        for (const work of [...running.values()]) end(work, outcome, event.time)
        thread.thinking = false
        break
      }
      case "plan":
        event.steps.forEach((step) => titles.set(step.id, step.title))
        if (event.version > version) {
          version = event.version
          thread.plan = {
            steps: event.steps.map(({ title, status }) => ({
              content: title,
              status,
            })),
            at: index,
          }
        }
        break
      case "input":
        // A message to the main agent (a task's result or status) makes it its turn.
        if (event.agent === "main") thread.thinking = true
        if (event.attachments && thread.attachments.length === 0)
          thread.attachments = event.attachments
        break
    }
  })
  thread.items = thread.items
    .map((item, index) => ({ item, index }))
    .sort(
      (a, b) =>
        (order.get(a.item.key) ?? a.index) -
          (order.get(b.item.key) ?? b.index) || a.index - b.index
    )
    .map(({ item }) => item)
  groupAgents(thread, made, handedAt)
  return thread
}

/** One row of agents per main-agent turn, so the main agent's words stay in order between rows. Agents keep their
 * hand-over order, so none moves when one ends. */
function groupAgents(
  thread: Thread,
  made: Task[],
  handedAt: ReadonlyMap<string, number>
) {
  const items = thread.items.filter(
    (item): item is Extract<Item, { kind: "task" }> => item.kind === "task"
  )
  thread.tasks = new Map(items.map((item) => [item.key, item.task]))
  const tasks = items
    .map((item) => item.task)
    .sort((a, b) => made.indexOf(a) - made.indexOf(b))
  const batches: Task[][] = []
  for (const task of tasks) {
    const batch = batches.at(-1)
    const together =
      batch && handedAt.get(batch[0].key) === handedAt.get(task.key)
    if (together) batch.push(task)
    else batches.push([task])
  }
  for (const batch of batches) {
    if (batch.length < 2) continue
    const mine = items.filter((item) => batch.includes(item.task))
    // The first task stays first, so the row stays the same item (and stays open) as tasks end.
    const one: Item = { kind: "agents", key: batch[0].key, tasks: batch }
    thread.items[thread.items.indexOf(mine.at(-1)!)] = one
    thread.items = thread.items.filter(
      (item) => item.kind !== "task" || !batch.includes(item.task)
    )
  }
}

/** What the agent said, then its steps, notes and desktop turns until it says something again. */
export type Phase = {
  kind: "phase"
  key: string
  said: string
  entries: TaskEntry[]
}

/** Steps that mark plan steps done or ask the main agent get lines of their own. */
export function isPlanLine(step: Step): boolean {
  const { tool } = stepTool(step)
  return (
    (tool === FINISH_STEP || tool === ASK) && step.action?.status !== "error"
  )
}

/** A new phase starts wherever the agent says something. Notes before any step stay ungrouped. */
export function phasesOf(entries: TaskEntry[]): (TaskEntry | Phase)[] {
  const out: (TaskEntry | Phase)[] = []
  let phase: Phase | null = null
  for (const entry of entries) {
    if (entry.kind === "step" && isPlanLine(entry.step)) {
      phase = null
      out.push(entry)
      continue
    }
    if (entry.kind === "step" && (entry.step.thought || !phase)) {
      phase = {
        kind: "phase",
        key: entry.key,
        said: entry.step.thought,
        entries: [],
      }
      out.push(phase)
    }
    if (phase) phase.entries.push(entry)
    else out.push(entry)
  }
  return out
}

export const stepTool = (step: Step) => ({
  tool: step.action?.tool ?? step.call?.name ?? "",
  args: step.action?.args ?? step.call?.args ?? {},
})

/** An action held back on purpose has a reason and does not count. */
export const stepFailed = (step: Step) =>
  step.action?.status === "error" && !step.action.reason

export function stepUnderWay(task: Task): Step | null {
  const last = task.entries.findLast((entry) => entry.kind === "step")
  return last?.kind === "step" && !last.step.action && last.step.call
    ? last.step
    : null
}

/** The last step a task asked for, running or done. */
export function lastAsked(task: Task): string | null {
  const last = task.entries.findLast((entry) => entry.kind === "step")
  return last?.kind === "step" && last.step.call ? last.key : null
}

/** The step under way, or thinking. A step finished within its minimum display time (`lately`) still shows, so a
 * quick step doesn't flicker past. */
export function doingNow(task: Task, lately: string | null = null): string {
  const call = stepUnderWay(task)?.call
  if (call?.name === ASK) return t().run.work.waiting.answer
  if (call) return describeAction(call.name, call.args).label
  const last = task.entries.findLast((entry) => entry.kind === "step")
  const done =
    lately !== null && last?.kind === "step" && last.key === lately
      ? last.step.call
      : null
  return done && done.name !== ASK
    ? describeAction(done.name, done.args).label
    : t().run.busy.model
}

/** Whether its last control line is open: the agent waits for the desktop back. */
export function awaitingDesktop(task: Task): boolean {
  const turn = task.entries.findLast((entry) => entry.kind === "control")
  return turn?.kind === "control" && turn.seconds === null
}

/** The earlier of the log's wait start (none while auto review is pending) and the status's (`took`). */
export function waitingFor(
  task: Task,
  took: number | null = null
): number | null {
  const last = task.entries.findLast((entry) => entry.kind === "step")
  const approval = last?.kind === "step" ? last.step.approval : undefined
  const reviewing =
    approval?.autoReview && !approval.reviewed && !approval.outcome
  const logged = reviewing ? null : task.waitingSince
  return logged === null || took === null
    ? (logged ?? took)
    : Math.min(logged, took)
}

/** Time since start up to `until`, minus waits for the user, including one open since `since`. */
export function workedFor(
  task: Task,
  until: number,
  since: number | null = null
): number {
  const waiting =
    since === null ? 0 : Math.max(0, until - Math.max(since, task.started))
  return Math.max(0, until - task.started - task.waited - waiting)
}

/** The task under way on the computer, else any under way. */
export const runningTask = (thread: Thread): Task | null => {
  const tasks = [...thread.tasks.values()].filter(
    (task) => task.outcome === "running"
  )
  return tasks.find((task) => task.agent === "computer") ?? tasks[0] ?? null
}

/** Rules from the tasks' memoryUsed notes, each once, in order first cited. */
export function citedMemories(thread: Thread): Remembered[] {
  const cited = new Map<string, Remembered>()
  for (const task of thread.tasks.values())
    for (const entry of task.entries)
      if (entry.kind === "memory" && !cited.has(entry.id))
        cited.set(entry.id, { id: entry.id, text: entry.text })
  return [...cited.values()]
}
