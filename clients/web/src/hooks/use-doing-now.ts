import { useEffect, useState } from "react"

import { doingNow, lastAsked, type Task } from "@/lib/thread"

const SHORTEST_MS = 1000

/** Each step shows at least SHORTEST_MS, so a quick one stays readable; the next step replaces it at once. */
export function useDoingNow(task: Task | null): string {
  const asked = task ? lastAsked(task) : null
  const [prev, setPrev] = useState(asked)
  // Only a step arriving while the line is shown is held, not one there on mount.
  const [lately, setLately] = useState<string | null>(null)
  if (asked !== prev) {
    setPrev(asked)
    setLately(asked)
  }
  useEffect(() => {
    if (lately === null) return
    const timer = window.setTimeout(() => setLately(null), SHORTEST_MS)
    return () => window.clearTimeout(timer)
  }, [lately])
  return task ? doingNow(task, lately) : ""
}
