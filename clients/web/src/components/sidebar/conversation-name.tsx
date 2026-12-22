import { useLayoutEffect, useRef, useState } from "react"
import { cn } from "cn"

import { reducedMotion } from "@/lib/motion"

/** Shows the first message until a title arrives. Only a title that arrives while mounted rolls in. */
export function ConversationName({
  name,
  placeholder,
  naming,
}: {
  name: string | null
  placeholder: string
  naming: boolean // the run is working and has no name yet
}) {
  const [arrives] = useState(() => name === null && !reducedMotion())
  const [rolled, setRolled] = useState(false)
  const rolling = name !== null && arrives && !rolled
  const line = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const element = line.current
    if (!rolling || !element) return
    const { width } = element.getBoundingClientRect()
    const [message, title] = element.children
    const characters = rollingCharacters(
      placed(message, width),
      placed(title, width)
    )
    element.append(...characters)
    // Rejects if the roll is cut short by an unmount or a rerun.
    Promise.all(
      element.getAnimations({ subtree: true }).map(({ finished }) => finished)
    ).then(
      () => setRolled(true),
      () => {}
    )
    return () => characters.forEach((character) => character.remove())
  }, [rolling])
  if (name === null)
    return (
      <span
        className={cn(
          // The shimmer band matches the row's background, including hover and selection.
          naming &&
            "shimmer [--shimmer-surface:var(--sidebar)] group-hover/menu-button:[--shimmer-surface:var(--sidebar-accent-solid)] group-data-active/menu-button:[--shimmer-surface:var(--sidebar-accent-solid)]"
        )}
      >
        {placeholder}
      </span>
    )
  // The invisible copies keep the line's size and give each character's plain-text position. The row clips the roll.
  if (rolling)
    return (
      <span ref={line} aria-label={name} className="relative block">
        <span className="invisible absolute">{placeholder}</span>
        <span className="invisible">{name}</span>
      </span>
    )
  return <>{name}</>
}

// About 600ms for the wave to cross a full row.
const MS_PER_PX = 3

// Characters in the same column share their timing, so an arriving character never overlaps one still leaving.
const COLUMN_PX = 8

const GRAPHEMES = new Intl.Segmenter(undefined, { granularity: "grapheme" })

/** A visible character and its plain-text position, on the page (start) and within the row (x). */
type Placed = { segment: string; start: number; x: number }

/** Measured from the laid-out text: laying out each character alone would lose kerning and shift what follows. */
function placed(copy: Element, width: number) {
  const text = copy.firstChild as Text
  const { left } = copy.getBoundingClientRect()
  const range = document.createRange()
  const characters: Placed[] = []
  for (const { segment, index } of GRAPHEMES.segment(text.data)) {
    if (!segment.trim()) continue
    range.setStart(text, index)
    range.setEnd(text, index + segment.length)
    const start = range.getBoundingClientRect().left
    if (start - left >= width) break
    characters.push({ segment, start, x: start - left })
  }
  return characters
}

/** A prefix the message and the name share stays in place; every other character rolls. */
function rollingCharacters(message: Placed[], name: Placed[]) {
  const first = name.findIndex(
    ({ segment, start }, index) =>
      segment !== message[index]?.segment ||
      Math.abs(start - message[index].start) > 0.5
  )
  const same = first < 0 ? name.length : first
  return [
    ...name
      .slice(0, same)
      .map((character) => rollingSpan(character, "name-char-kept")),
    ...message
      .slice(same)
      .map((character) => rollingSpan(character, "name-char-out")),
    ...name
      .slice(same)
      .map((character) => rollingSpan(character, "name-char-in")),
  ]
}

function rollingSpan({ segment, start, x }: Placed, className: string) {
  const span = document.createElement("span")
  span.className = className
  span.textContent = segment
  // Each column gets a slightly different delay, duration and tilt, because an even wave looks mechanical.
  const column = Math.round(x / COLUMN_PX)
  const at = x * MS_PER_PX * (1 + 0.15 * noise(column, 2))
  const duration = 300 * (1 + 0.27 * noise(column, 1))
  // A tilted box is drawn from a whole device pixel, so start on one, or its text hops when the roll starts and lands.
  const edge = Math.floor(start * devicePixelRatio) / devicePixelRatio
  span.style.left = `${x - (start - edge)}px`
  span.style.paddingLeft = `${start - edge}px`
  span.style.setProperty("--at", `${at}ms`)
  span.style.setProperty("--for", `${duration}ms`)
  span.style.setProperty("--tilt", `${3 * noise(column, 3)}deg`)
  return span
}

/** Repeatable noise from -1 to 1 for a column, with a different sequence per channel. */
function noise(column: number, channel: number) {
  const seed = Math.sin(column * 12.9898 + channel * 78.233) * 43758.5453
  return (seed - Math.floor(seed)) * 2 - 1
}
