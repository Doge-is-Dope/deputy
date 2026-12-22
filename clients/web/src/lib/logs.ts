import type { AgentUsage, Cost, EndEvent, RunEvent, Tokens } from "@/lib/api"

/** A turn's or task's log so far (agent/session.py), with the positions of replies the page saw being written. */
export type SessionLog = {
  id: string
  events: readonly RunEvent[]
  streamed?: ReadonlySet<number>
}

type Start = Extract<RunEvent, { type: "start" }>

/** Null if any is unknown. */
function costOf(costs: (Cost | null)[]): Cost | null {
  if (costs.some((cost) => cost == null)) return null
  const total: Cost = {
    input: 0,
    cached: 0,
    cache_write: 0,
    output: 0,
    search: 0,
  }
  for (const cost of costs as Cost[])
    for (const kind of Object.keys(total) as (keyof Cost)[])
      total[kind] += cost[kind] ?? 0
  return total
}

function usageOf(all: Tokens[]): Tokens {
  const total: Tokens = {
    input: 0,
    cached: 0,
    cache_write: 0,
    output: 0,
    reasoning: 0,
    searches: 0,
  }
  for (const tokens of all)
    for (const kind of Object.keys(total) as (keyof Tokens)[])
      total[kind] += tokens[kind] ?? 0
  return total
}

/** In the order first used. */
function agentsOf(ends: EndEvent[]): AgentUsage[] {
  const by = new Map<string, AgentUsage[]>()
  for (const end of ends)
    for (const each of end.agents ?? []) {
      const key = `${each.agent} ${each.model}`
      by.set(key, [...(by.get(key) ?? []), each])
    }
  return [...by.values()].map((same) => ({
    agent: same[0].agent,
    model: same[0].model,
    usage: usageOf(same.map((each) => each.usage)),
    cost: costOf(same.map((each) => each.cost)),
  }))
}

/** Returns `last` while nothing changed, so the merge need not be redone. */
export function sameLogs(
  last: readonly SessionLog[] | undefined,
  now: readonly SessionLog[]
): readonly SessionLog[] {
  const same =
    last?.length === now.length &&
    now.every(
      (log, at) =>
        log.id === last[at].id &&
        log.events === last[at].events &&
        log.streamed === last[at].streamed
    )
  return same ? last : now
}

/**
 * One event list in written order (lib/thread.ts), task events tagged with `task`. Another log's screenshot is named
 * "<log>/<file>" (api.screenshotUrl). Once `quiet` with every log ended, it gets the last turn's end, timed at the
 * last log's end, with every log's usage. `streamed`: positions of replies the page saw being written.
 */
export function mergeSession(
  logs: readonly SessionLog[],
  quiet: boolean
): { events: RunEvent[]; streamed: Set<number> } {
  const starts = new Map<string, Start>()
  for (const log of logs)
    if (log.events[0]?.type === "start") starts.set(log.id, log.events[0])
  const first = logs.find(
    (log) => (starts.get(log.id)?.kind ?? "turn") === "turn"
  )?.id
  // A task log read with its turn waits for the hand-over to place it; one read alone (live view) announces itself.
  const turns = new Set(
    logs.flatMap((log) =>
      (starts.get(log.id)?.kind ?? "turn") === "turn" ? [log.id] : []
    )
  )
  const announced = new Set(
    logs.flatMap((log) =>
      log.events.flatMap((event) =>
        event.type === "task" && event.record ? [event.record] : []
      )
    )
  )
  const order = new Map(logs.map((log, at) => [log.id, at]))
  const written = logs
    .flatMap((log) =>
      log.events.map((event, at) => ({ log: log.id, at, event }))
    )
    .sort(
      (a, b) =>
        a.event.time - b.event.time ||
        order.get(a.log)! - order.get(b.log)! ||
        a.at - b.at
    )
  const events: RunEvent[] = []
  const streamed = new Set<number>()
  const ends: EndEvent[] = []
  let lastTurnEnd: EndEvent | null = null
  let open = 0
  for (const { log, at, event } of written) {
    const start = starts.get(log)
    const task = start?.kind === "task" ? start : null
    if (task && turns.has(task.parent ?? "") && !announced.has(log)) continue
    if (event.type === "start") {
      open++
      if (task && !announced.has(log))
        events.push({
          type: "task",
          state: "started",
          id: task.id ?? "",
          agent: task.agent ?? "",
          brief: task.goal,
          title: task.title ?? "",
          record: log,
          time: event.time,
        })
      else if (!task && log === first) events.push(event)
      continue
    }
    if (event.type === "end") {
      open--
      ends.push(event)
      if (task)
        events.push({
          type: "task",
          state:
            event.stop_reason === "stopped"
              ? "stopped"
              : event.stop_reason === "error"
                ? "failed"
                : "ended",
          id: task.id ?? "",
          agent: task.agent ?? "",
          brief: task.goal,
          title: task.title ?? "",
          record: log,
          time: event.time,
        })
      else lastTurnEnd = event
      continue
    }
    let shown: RunEvent = task ? { ...event, task: task.id } : event
    if (
      log !== first &&
      "screenshot" in shown &&
      typeof shown.screenshot === "string"
    )
      shown = { ...shown, screenshot: `${log}/${shown.screenshot}` }
    if (logs[order.get(log)!].streamed?.has(at)) streamed.add(events.length)
    events.push(shown)
  }
  const arrived = logs.every((log) => starts.has(log.id))
  if (quiet && arrived && open === 0 && lastTurnEnd !== null)
    events.push({
      ...lastTurnEnd,
      // A stopped task can end after its turn.
      time: Math.max(...ends.map((end) => end.time)),
      usage: usageOf(ends.map((end) => end.usage).filter(Boolean)),
      cost: costOf(ends.map((end) => end.cost)),
      agents: agentsOf(ends),
    })
  return { events, streamed }
}
