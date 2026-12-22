import type { Conversation, RunSummary } from "@/lib/api"

/** Beside the projects (by id) and the recents (null). */
export const STARRED = Symbol("starred")
export type Place = typeof STARRED | string | null

/** A starred one is also in its project, which still holds it; others go in their project or the recents. */
export function placesOf(conversation: Conversation): Place[] {
  if (!conversation.starred) return [conversation.project]
  return conversation.project === null
    ? [STARRED]
    : [STARRED, conversation.project]
}

/** Each most recently active first; projects ordered by their latest conversation. */
export function sectionsOf(conversations: Conversation[]) {
  const starred: Conversation[] = []
  const projects = new Map<string, Conversation[]>()
  const recents: Conversation[] = []
  for (const conversation of conversations)
    for (const place of placesOf(conversation)) {
      if (place === STARRED) starred.push(conversation)
      else if (place === null) recents.push(conversation)
      else projects.set(place, [...(projects.get(place) ?? []), conversation])
    }
  return { starred, projects: [...projects], recents }
}

/** Stars clicked that the lists don't show yet, by conversation. */
export type Stars = Readonly<
  Record<string, { starred: boolean; waiting: number }>
>

export const starGiven = (
  stars: Stars,
  id: string,
  starred: boolean
): Stars => ({
  ...stars,
  [id]: { starred, waiting: (stars[id]?.waiting ?? 0) + 1 },
})

/** A failed last request drops the star at once; otherwise it stays until the lists show it (settledStars). Known
 * gap, on purpose: a later click failing before an earlier one succeeds leaves a stale star until the next click. */
export function starAnswered(
  stars: Stars,
  id: string,
  starred: boolean,
  taken: boolean
): Stars {
  const given = stars[id]
  if (!given) return stars
  const waiting = given.waiting - 1
  if (!taken && waiting === 0 && given.starred === starred)
    return withoutStars(stars, [id])
  return { ...stars, [id]: { ...given, waiting } }
}

/** Stars with no pending request that the lists now show, or whose conversation is listed nowhere (`listed` gives
 * undefined). */
export const settledStars = (
  stars: Stars,
  listed: (id: string) => boolean | undefined
) =>
  Object.keys(stars).filter((id) => {
    const shown = listed(id)
    return (
      stars[id].waiting === 0 &&
      (shown === undefined || shown === stars[id].starred)
    )
  })

export const withoutStars = (stars: Stars, ids: string[]): Stars =>
  Object.fromEntries(Object.entries(stars).filter(([id]) => !ids.includes(id)))

/** Copies only those whose star differs, so other rows skip rendering. */
export function withStars<T extends Conversation | undefined>(
  conversations: T[],
  stars: Stars
): T[] {
  return conversations.map((conversation) =>
    conversation &&
    conversation.id in stars &&
    stars[conversation.id].starred !== conversation.starred
      ? { ...conversation, starred: stars[conversation.id].starred }
      : conversation
  )
}

/** Its name, or its first message until it has one. */
export const nameOf = (conversation: Conversation) =>
  conversation.title ?? (conversation.goal || conversation.id)

/** Folds runs (oldest first) as storage.conversations_of does, for one not in the loaded pages. */
export function conversationOf(runs: RunSummary[]): Conversation | null {
  const [first, latest] = [runs[0], runs.at(-1)]
  if (!first || !latest) return null
  const title = runs.findLast((run) => run.title)?.title ?? null
  const { thread: id, project, starred, goal } = first
  return { id, project, starred, title, goal, last: latest.started, latest }
}

/** Most recently active first. Later lists win duplicates, from a conversation moving between requests. */
export function merged(lists: Conversation[][]): Conversation[] {
  const byId = new Map<string, Conversation>()
  for (const list of lists)
    for (const conversation of list) byId.set(conversation.id, conversation)
  return [...byId.values()].sort((a, b) => b.last - a.last)
}
