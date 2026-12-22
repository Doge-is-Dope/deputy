import type { RunEvent } from "@/lib/api"

/** The web searches of the reply being written, as its model event will have them. */
export type DraftSearch = {
  searching: boolean // one is under way
  searches: string[]
  sources: { url: string; title: string }[]
}
export const NO_SEARCH: DraftSearch = {
  searching: false,
  searches: [],
  sources: [],
}

export type EventBatchItem =
  | { event: RunEvent }
  | { draft: string; whole: boolean; final?: boolean; search?: DraftSearch }
export type EventState = {
  events: RunEvent[]
  draft: string
  final: boolean // the draft is the final reply, as the model said from its start
  search: DraftSearch
  streamed: ReadonlySet<number>
}

/** Apply one frame of stream data; a persisted reply replaces the transient draft. */
export function applyEventBatch(
  current: EventState,
  batch: EventBatchItem[]
): EventState {
  // Copied only once an event arrives; a text-only frame keeps the list and the thread built from it.
  let { events, draft, final, search, streamed } = current
  for (const item of batch) {
    if ("draft" in item) {
      draft = item.whole ? item.draft : draft + item.draft
      if (item.whole) {
        final = item.final ?? false
        search = item.search ?? NO_SEARCH
      }
      continue
    }
    const { event } = item
    if (
      (event.type === "model" && event.agent === "main") ||
      event.type === "end"
    ) {
      if (draft && event.type === "model")
        streamed = new Set(streamed).add(events.length)
      draft = ""
      final = false
      search = NO_SEARCH
    }
    if (events === current.events) events = [...events]
    events.push(event)
  }
  return { events, draft, final, search, streamed }
}

/**
 * server.py's format: one id and data line per event, comments as keepalive, "done" last. The reply being written
 * comes between events without an id: "draft" (all so far, whether final, its searches), then "delta"s. True once "done" arrives.
 */
export async function readEvents(
  body: ReadableStream<Uint8Array>,
  onEvent: (event: RunEvent, id: string) => void,
  onDraft: (
    text: string,
    whole: boolean,
    final: boolean,
    search: DraftSearch
  ) => void
): Promise<boolean> {
  const reader = body.getReader()
  const decoder = new TextDecoder()
  let buffer = ""
  for (;;) {
    const { value, done } = await reader.read()
    if (done) return false
    buffer += decoder.decode(value, { stream: true })
    let end
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const fields: Record<string, string> = {}
      for (const line of buffer.slice(0, end).split("\n")) {
        const colon = line.indexOf(":")
        if (colon > 0)
          fields[line.slice(0, colon)] = line.slice(colon + 1).trimStart()
      }
      buffer = buffer.slice(end + 2)
      const data = fields.data ? JSON.parse(fields.data) : {}
      if (fields.event === "done") return true
      if (fields.event === "draft" || fields.event === "delta")
        onDraft(
          data.text,
          fields.event === "draft",
          data.final === true,
          data.searching || data.searches?.length
            ? {
                searching: data.searching === true,
                searches: data.searches ?? [],
                sources: data.sources ?? [],
              }
            : NO_SEARCH
        )
      else if (fields.data) onEvent(data, fields.id ?? "")
    }
  }
}
