import { useCallback, useEffect, useState } from "react"

import type { Conversation } from "@/lib/api"

const KEY = "seen"

/** `at`: seen up to, in run times. `since`: everything before counts as seen. */
type Seen = { since: number; at: Record<string, number> }

/** Undefined the first time; null when this browser stores nothing (private mode). */
function load(): Seen | null | undefined {
  let raw: string | null
  try {
    raw = localStorage.getItem(KEY)
  } catch {
    return null
  }
  try {
    const stored = JSON.parse(raw ?? "null")
    if (
      typeof stored?.since === "number" &&
      stored.at &&
      typeof stored.at === "object"
    )
      return stored
  } catch {
    // Invalid, so start over.
  }
  return undefined
}

/**
 * Keeps replies and failures marked until opened, across reloads. Uses the runtime's time (`ended`), so the browser's
 * clock need not agree. The first time, everything ended counts as seen; a browser that stores nothing marks nothing.
 */
export function useSeen(conversations: Conversation[] | null) {
  const [seen, setSeen] = useState(load)
  if (seen === undefined && conversations)
    setSeen({
      since: Math.max(
        0,
        ...conversations.map(({ latest }) => latest.ended ?? latest.started)
      ),
      at: {},
    })

  useEffect(() => {
    if (!seen) return
    try {
      localStorage.setItem(KEY, JSON.stringify(seen))
    } catch {
      // Not stored; it holds until reload.
    }
  }, [seen])

  /** `until`: its latest run's end, or start while it runs. */
  const markSeen = useCallback(
    (conversation: string, until: number) =>
      setSeen((current) => {
        if (!current || (current.at[conversation] ?? current.since) >= until)
          return current
        return { ...current, at: { ...current.at, [conversation]: until } }
      }),
    []
  )

  const isNew = useCallback(
    (conversation: string, ended: number | null) =>
      !!seen && ended !== null && ended > (seen.at[conversation] ?? seen.since),
    [seen]
  )

  return { isNew, markSeen }
}
