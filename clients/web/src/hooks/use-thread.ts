import { useMemo } from "react"

import type { RunEvent } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { buildThread } from "@/lib/thread"

/** Rebuilt when the interface's language changes. */
export function useThread(events: RunEvent[]) {
  const messages = useT()
  return useMemo(() => buildThread(events, messages), [events, messages])
}
