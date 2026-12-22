import { useEffect, useState } from "react"

import { api, type Conversation, type SearchHit } from "@/lib/api"
import { sureHits } from "@/lib/search"

// Typing pause before querying (ms).
const PAUSE = 150

/** As many pages as have been read. */
type Answer = {
  words: string
  hits: SearchHit[]
  next: string | null // null on the last page
  added: number // hits the latest page added (0 for the first)
}
const NONE: Answer = { words: "", hits: [], next: null, added: 0 }

/** Searches conversations by title and content, a page at a time. Until an answer arrives, `hits` holds sure hits
 * (sureHits) or the last answer while the query only grows, so rows don't vanish and return. Null for none, [] for
 * empty queries and failures. `added`: hits from the latest page, for their entrance. */
export function useSearch(
  query: string,
  conversations: Conversation[] // matched by name until the answer arrives
) {
  const words = query.trim()
  const [answer, setAnswer] = useState(NONE)
  const [reading, setReading] = useState(false)

  useEffect(() => {
    if (!words) return
    const abort = new AbortController()
    const timer = setTimeout(() => {
      api
        .search(words, null, abort.signal)
        .catch(() => (abort.signal.aborted ? null : { items: [], next: null }))
        .then(
          (page) =>
            page &&
            setAnswer({ words, hits: page.items, next: page.next, added: 0 })
        )
    }, PAUSE)
    return () => {
      clearTimeout(timer)
      abort.abort()
    }
  }, [words])

  const answered = answer.words === words
  const more =
    answered && answer.next !== null && !reading
      ? () => {
          setReading(true)
          void api
            .search(words, answer.next)
            .catch(() => ({ items: [], next: null })) // a page that fails ends the list
            .then((page) => {
              setReading(false)
              setAnswer((now) =>
                now === answer
                  ? {
                      words,
                      hits: [...answer.hits, ...page.items],
                      next: page.next,
                      added: page.items.length,
                    }
                  : now
              )
            })
        }
      : null

  if (!words) return { hits: [], more: null, reading: false, added: 0 }
  if (answered) return { hits: answer.hits, more, reading, added: answer.added }
  // Typing further: the last answer holds everything the next can, so it stays rather than dropping rows it can't
  // recheck (a snippet shows one match).
  const further =
    answer.words !== "" &&
    words.toLocaleLowerCase().startsWith(answer.words.toLocaleLowerCase())
  const sure = further
    ? answer.hits
    : sureHits(words, conversations, answer.hits)
  return {
    hits: sure.length > 0 ? sure : null,
    more: null,
    reading: false,
    added: 0,
  }
}
