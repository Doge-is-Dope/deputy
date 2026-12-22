import { useSyncExternalStore } from "react"

import { store } from "@/lib/store"

const KEY = "drafts"
/** The draft key for a new task, before it has a conversation. */
export const NEW_TASK = "new"

/** Kept for this tab (the visit if storage fails). Held outside React, so a keystroke re-renders only the composer. */
const drafts = store<Record<string, string>>(
  (() => {
    try {
      const stored = JSON.parse(sessionStorage.getItem(KEY) ?? "{}")
      return stored && typeof stored === "object" ? stored : {}
    } catch {
      return {}
    }
  })()
)

export function setDraft(conversation: string, text: string) {
  const next = { ...drafts.get() }
  if (text) next[conversation] = text
  else delete next[conversation]
  try {
    sessionStorage.setItem(KEY, JSON.stringify(next))
  } catch {
    // Not stored; they hold until reload.
  }
  drafts.set(next)
}

export const draftOf = (conversation: string) =>
  drafts.get()[conversation] ?? ""

/** Changes a draft, such as adding or relabelling a picture's comments. */
export function editDraft(
  conversation: string,
  change: (text: string) => string
) {
  const current = draftOf(conversation)
  const next = change(current)
  if (next !== current) setDraft(conversation, next)
}

export function useDraft(conversation: string) {
  return useSyncExternalStore(drafts.subscribe, () => draftOf(conversation))
}
