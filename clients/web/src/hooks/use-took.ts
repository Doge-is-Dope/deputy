import { useState } from "react"

/** From the status (`since`), which knows before the log. Kept while the log shows the agent `waiting`, since the
 * status may learn first that the desktop is back. The timer stays stopped until the log gives the duration. */
export function useTook(since: number | null, waiting: boolean) {
  const [took, setTook] = useState<number | null>(null)
  if (took !== since && (since !== null || !waiting)) setTook(since)
  return took
}
