import { useState } from "react"

import type { Conversation } from "@/lib/api"
import { nameOf } from "@/lib/conversations"

/** In its sidebar row or the header. Enter or blur saves a changed, nonempty name; Escape cancels. */
export function useRename(
  conversation: Conversation,
  onRename: (id: string, title: string) => Promise<{ title: string } | null>
) {
  const [draft, setDraft] = useState<string | null>(null)
  // Shown until the list has it or the rename fails.
  const [given, setGiven] = useState<string | null>(null)
  if (given !== null && conversation.title === given) setGiven(null)
  const title = given ?? conversation.title
  // A remount per rename skips the roll-in animation (ConversationName).
  const [renames, setRenames] = useState(0)
  const commit = () => {
    if (draft === null) return
    const next = draft.trim()
    setDraft(null)
    if (!next || next === (title ?? nameOf(conversation))) return
    setGiven(next)
    setRenames((count) => count + 1)
    // As the runtime saved it: spaces collapsed, length capped.
    void onRename(conversation.id, next).then((renamed) =>
      setGiven(renamed?.title ?? null)
    )
  }
  return {
    draft,
    setDraft,
    title,
    renames,
    start: () => setDraft(title ?? nameOf(conversation)),
    cancel: () => setDraft(null),
    commit,
  }
}
