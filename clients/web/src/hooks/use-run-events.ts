import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useSyncExternalStore,
} from "react"

import { eventsUrl, RETRY_MS, type RunEvent } from "@/lib/api"
import {
  applyEventBatch,
  NO_SEARCH,
  readEvents,
  type DraftSearch,
  type EventBatchItem,
} from "@/lib/events"
import { mergeSession, sameLogs, type SessionLog } from "@/lib/logs"
import { answered } from "@/lib/session"

/** "missing": the runtime has no such run. "done": nothing more will come. */
export type StreamPhase =
  "connecting" | "open" | "retrying" | "missing" | "done"

type Stream = {
  events: RunEvent[]
  phase: StreamPhase
  draft: string
  final: boolean
  search: DraftSearch
  streamed: ReadonlySet<number>
}

const FRESH: Stream = {
  events: [],
  phase: "connecting",
  draft: "",
  final: false,
  search: NO_SEARCH,
  streamed: new Set(),
}

/** Shared by everything showing the run: its conversation and the live view. */
type Shared = {
  state: Stream
  readers: Set<{ changed: () => void; ended: () => void }>
  retryNow: () => void
  close: () => void
}
const streams = new Map<string, Shared>()
// Ended runs' events are kept for the next read. `ended` holds those no one reads now, oldest first.
const KEEP_ENDED = 100
const ended = new Set<string>()

/**
 * Retries on its own from the event after the last one (Last-Event-ID), so what is shown stays. Uses fetch because
 * EventSource gives up on any non-200 (the dev server's 502 during a restart) and can't tell 404 from unreachable.
 */
function openStream(run: string): Shared {
  const shared: Shared = {
    state: FRESH,
    readers: new Set(),
    retryNow: () => {},
    close: () => {},
  }
  const update = (change: (current: Stream) => Partial<Stream>) => {
    shared.state = { ...shared.state, ...change(shared.state) }
    for (const reader of shared.readers) reader.changed()
  }
  // A replay brings hundreds of events and a reply arrives a few words at a time, so render once per frame.
  let pending: EventBatchItem[] = []
  let frame = 0
  const flush = () => {
    frame = 0
    const batch = pending
    pending = []
    if (batch.length) update((current) => applyEventBatch(current, batch))
  }
  const write = (
    draft: string,
    whole: boolean,
    final = false,
    search = NO_SEARCH
  ) => {
    pending.push({ draft, whole, final, search })
    frame ||= requestAnimationFrame(flush)
  }
  const url = eventsUrl(run)
  const stop = new AbortController()
  let lastId = ""
  let failures = 0
  let timer = 0
  let waiting = false

  async function connect() {
    waiting = false
    try {
      const response = await fetch(url, {
        headers: {
          Accept: "text/event-stream",
          ...(lastId && { "Last-Event-ID": lastId }),
        },
        cache: "no-store",
        signal: stop.signal,
      })
      answered(response)
      if (response.status === 404) {
        update(() => ({ phase: "missing" }))
        return
      }
      if (!response.ok || !response.body) throw new Error(response.statusText)
      failures = 0
      update(() => ({ phase: "open" }))
      // A partial reply from before the drop may be logged by now; it arrives again as it stands.
      write("", true)
      const ended = await readEvents(
        response.body,
        (event, id) => {
          pending.push({ event })
          if (id) lastId = id
          frame ||= requestAnimationFrame(flush)
        },
        write
      )
      if (ended) {
        cancelAnimationFrame(frame)
        flush()
        update(() => ({
          phase: "done",
          draft: "",
          final: false,
          search: NO_SEARCH,
        }))
        for (const reader of shared.readers) reader.ended()
        return
      }
    } catch {
      if (stop.signal.aborted) return
    }
    update(() => ({ phase: "retrying" }))
    waiting = true
    timer = window.setTimeout(
      connect,
      RETRY_MS[Math.min(failures++, RETRY_MS.length - 1)]
    )
  }
  shared.retryNow = () => {
    if (!waiting) return
    window.clearTimeout(timer)
    connect()
  }
  shared.close = () => {
    stop.abort()
    window.clearTimeout(timer)
    cancelAnimationFrame(frame)
  }
  connect()
  return shared
}

/** The first reader opens the stream and the last closes it. A reader arriving after the end is told at once. */
function readStream(run: string, changed: () => void, onEnded: () => void) {
  let shared = streams.get(run)
  if (!shared) streams.set(run, (shared = openStream(run)))
  // Read again after it ended, so no reply is being written live.
  else if (ended.delete(run))
    shared.state = { ...shared.state, streamed: FRESH.streamed }
  const reader = { changed, ended: onEnded }
  shared.readers.add(reader)
  if (shared.state.phase === "done") onEnded()
  return () => {
    shared.readers.delete(reader)
    // A reader that resubscribes at once (a session's view adding a log) keeps it as is, with replies being written.
    queueMicrotask(() => leave(run, shared))
  }
}

/** Closes a stream nothing reads, keeping an ended run's a while. */
function leave(run: string, shared: Shared) {
  if (shared.readers.size || streams.get(run) !== shared) return
  shared.close()
  if (shared.state.phase !== "done") {
    streams.delete(run)
    return
  }
  ended.add(run)
  for (const oldest of ended) {
    if (ended.size <= KEEP_ENDED) break
    ended.delete(oldest)
    streams.delete(oldest)
  }
}

/** Changes to the reply being written keep the same list, so the live view doesn't redraw. */
export function useRunLog(run: string | null): RunEvent[] {
  const subscribe = useCallback(
    (changed: () => void) =>
      run ? readStream(run, changed, () => {}) : () => {},
    [run]
  )
  return useSyncExternalStore(
    subscribe,
    () => (run && streams.get(run)?.state.events) || FRESH.events
  )
}

const NOTHING_MERGED = { events: [] as RunEvent[], streamed: new Set<number>() }

function draftOf(states: readonly Stream[]): {
  draft: string
  final: boolean
  search: DraftSearch
} {
  const writing = states.find(
    (state) => state.draft || state.final || state.search !== NO_SEARCH
  )
  return {
    draft: writing?.draft ?? "",
    final: writing?.final ?? false,
    search: writing?.search ?? NO_SEARCH,
  }
}

/** Missing if the first log is, done once all are, else retrying or open if any is. */
function phaseOf(states: readonly Stream[]): StreamPhase {
  if (states[0]?.phase === "missing") return "missing"
  if (
    states.every((state) => state.phase === "done" || state.phase === "missing")
  )
    return "done"
  if (states.some((state) => state.phase === "retrying")) return "retrying"
  if (states.some((state) => state.phase === "open")) return "open"
  return "connecting"
}

/**
 * A session's logs (first turn first) merged as the conversation shows them (lib/logs.ts), with replies being written.
 * Ends once `quiet`. `onDone` fires once each log has ended; a change of `wake` retries a dropped stream at once.
 */
export function useSessionEvents(
  logs: readonly string[],
  quiet: boolean,
  onDone?: () => void,
  wake = 0
) {
  const key = logs.join(" ")
  const onDoneRef = useRef(onDone)
  useEffect(() => {
    onDoneRef.current = onDone
  })
  const subscribe = useCallback(
    (changed: () => void) => {
      const leaving = key
        .split(" ")
        .filter(Boolean)
        .map((run) => readStream(run, changed, () => onDoneRef.current?.()))
      return () => leaving.forEach((leave) => leave())
    },
    [key]
  )
  // Stable while no stream changed, or the session redraws; the logs stay when only the reply changed, so frames
  // don't merge everything again.
  const kept = useRef<{
    key: string
    states: Stream[]
    logged: readonly SessionLog[]
  } | null>(null)
  const { states, logged } = useSyncExternalStore(subscribe, () => {
    const now = logs.map((run) => streams.get(run)?.state ?? FRESH)
    const last = kept.current
    if (
      last?.key === key &&
      last.states.every((state, at) => state === now[at])
    )
      return last
    const logged = sameLogs(
      last?.logged,
      now.map((state, at) => ({
        id: logs[at],
        events: state.events,
        streamed: state.streamed,
      }))
    )
    return (kept.current = { key, states: now, logged })
  })
  useEffect(() => {
    for (const run of key.split(" ")) streams.get(run)?.retryNow()
  }, [key, wake])
  // Drawn once all logs are read: a task without its log would seem to run to the end, and a clock never goes back.
  const read = states.every(
    (state) => state.phase === "done" || state.phase === "missing"
  )
  const merged = useMemo(
    () => (quiet && !read ? NOTHING_MERGED : mergeSession(logged, quiet)),
    [logged, quiet, read]
  )
  const phase = phaseOf(states)
  return {
    events: merged.events,
    phase,
    done: phase === "done",
    ...draftOf(states),
    streamed: merged.streamed,
  }
}
