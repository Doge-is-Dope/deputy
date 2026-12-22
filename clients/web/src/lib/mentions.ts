import { createContext } from "react"

/** So a message can mark where it names a computer (UserMessage). */
export const ComputerNames = createContext<{ name: string; id: string }[]>([])

/** Before a picked computer's name: two en spaces leave room for its 20px icon. Sent as a plain @. */
export const PICKED = "@  "
/** Ends a picked name, keeping what is typed next out of it: "Linux" then "2" isn't a computer "Linux 2". */
export const PICKED_END = "\u00a0"

export const plainMentions = (text: string) =>
  text.replaceAll(PICKED, "@").replaceAll(PICKED_END, " ")

/** `start` is where the @ or PICKED begins. */
export type Named = { start: number; end: number; name: string }

/** `lead` then a whole name, with no letter or digit around it (so emails match nothing). The longest fitting
 * name wins: "@Linux 一號" is not also "@Linux". With `end`, the match must run up to and include it. */
export function findNames(
  text: string,
  names: string[],
  lead = "@",
  end = ""
): Named[] {
  const longest = [...new Set(names.filter(Boolean))].sort(
    (a, b) => b.length - a.length
  )
  if (longest.length === 0) return []
  const quoted = (words: string) => words.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")
  const pattern = new RegExp(
    `(?<![A-Za-z0-9_])${quoted(lead)}(${longest.map(quoted).join("|")})${end ? quoted(end) : "(?![A-Za-z0-9_])"}`,
    "g"
  )
  return [...text.matchAll(pattern)].map((found) => ({
    start: found.index,
    end: found.index + found[0].length,
    name: found[1],
  }))
}

export function pieces(
  text: string,
  named: Named[]
): { text: string; name?: string }[] {
  const all: { text: string; name?: string }[] = []
  let at = 0
  for (const { start, end, name } of named) {
    if (start > at) all.push({ text: text.slice(at, start) })
    all.push({ text: text.slice(start, end), name })
    at = end
  }
  if (at < text.length) all.push({ text: text.slice(at) })
  return all
}

/** Picked from the @ list or typed after an @; `text` still has picked ones marked. */
export function mentioned(
  text: string,
  computers: { id: string; name: string }[]
): string[] {
  const all = computers.map((each) => each.name)
  const names = new Set(
    [...findNames(text, all, PICKED, PICKED_END), ...findNames(text, all)].map(
      (each) => each.name
    )
  )
  return computers.filter((each) => names.has(each.name)).map((each) => each.id)
}
