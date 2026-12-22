// Highlights matches; the runtime does the searching (GET /api/search).

import type { Conversation, SearchHit } from "@/lib/api"
import { nameOf } from "@/lib/conversations"

const pattern = (query: string) =>
  new RegExp(`(${query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "iu")

/** Marks each match of the query, ignoring case. */
export function marked(text: string, query: string) {
  const words = query.trim()
  if (!words) return [{ text, match: false }]
  return text
    .split(pattern(words))
    .map((piece, n) => ({ text: piece, match: n % 2 === 1 }))
    .filter((piece) => piece.text)
}

/** Shown until the answer arrives: loaded names that match, and earlier hits that still match. Latest first, like
 * the answer, so it only adds rows. */
export function sureHits(
  query: string,
  conversations: Conversation[],
  earlier: SearchHit[]
): SearchHit[] {
  const words = query.trim().toLocaleLowerCase()
  const has = (text: string | null) =>
    text !== null && text.toLocaleLowerCase().includes(words)
  const sure = new Map<string, SearchHit>()
  for (const conversation of conversations)
    if (has(nameOf(conversation)))
      sure.set(conversation.id, { conversation, snippet: null })
  for (const hit of earlier)
    if (has(hit.snippet)) sure.set(hit.conversation.id, hit)
    else if (has(nameOf(hit.conversation)))
      sure.set(hit.conversation.id, { ...hit, snippet: null })
  return [...sure.values()].sort(
    (a, b) => b.conversation.last - a.conversation.last
  )
}
