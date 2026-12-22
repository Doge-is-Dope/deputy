import { spring } from "@/lib/motion"

// A spring that looks settled in 0.3 s and overshoots slightly. It stays up to a pixel off until 450 ms.
const SEND_S = 0.3
const BOUNCE = 0.2
const SETTLE_MS = 450

type Point = { x: number; y: number }
type Box = Point & { width: number }
type Origin = Point & { right: number } // where the draft's text starts, and where its box ends

export type SentMessage = {
  thread: string
  run: string
  message: string | null // the message's id, null for the run's opening goal
  origin: Origin
  tiles: Box[] // in send order
}

/** Where a visible, single-line draft's text starts, measured before it clears. */
export function messageOrigin(input: HTMLTextAreaElement): Origin | null {
  const rect = input.getBoundingClientRect()
  const style = getComputedStyle(input)
  const top = parseFloat(style.paddingTop)
  const oneLine =
    top + parseFloat(style.lineHeight) + parseFloat(style.paddingBottom) + 1
  if (
    !rect.width ||
    input.value !== input.value.trim() ||
    input.scrollTop ||
    input.scrollLeft ||
    input.scrollHeight > oneLine
  )
    return null
  return {
    x:
      rect.left +
      parseFloat(style.borderLeftWidth) +
      parseFloat(style.paddingLeft),
    y: rect.top + parseFloat(style.borderTopWidth) + top,
    right: rect.right - parseFloat(style.borderRightWidth),
  }
}

/** Measured before the draft clears. */
export function tileOrigins(input: HTMLTextAreaElement): Box[] {
  return [...(input.form?.querySelectorAll("[data-tile]") ?? [])].map(
    (tile) => {
      const { left, top, width } = tile.getBoundingClientRect()
      return { x: left, y: top, width }
    }
  )
}

/** Moves the sent bubble from the draft to where it lands on one spring, while the view scrolls to `scrollTo`. The
 * fill narrows from the draft's box to the bubble; attachments grow from their tiles. Returns a stop function, or
 * null without doing anything when the text wraps or either end is off screen. */
export function moveSentMessage(
  bubble: HTMLElement,
  { message, origin, tiles }: SentMessage,
  scroller: HTMLElement,
  dock: HTMLElement | null,
  scrollTo: (() => number) | null
) {
  const style = getComputedStyle(bubble)
  const px = (value: string) => parseFloat(value)
  const padLeft = px(style.borderLeftWidth) + px(style.paddingLeft)
  const padTop = px(style.borderTopWidth) + px(style.paddingTop)
  const box = bubble.getBoundingClientRect()
  // Scaled from the tile's top-left corner, keeping the tile's on-screen corner radius.
  const attached = [
    ...bubble.parentElement!.querySelectorAll<HTMLElement>("[data-sent-index]"),
  ].flatMap((element) => {
    const from = tiles[Number(element.dataset.sentIndex)]
    if (!from) return []
    const { width } = element.getBoundingClientRect()
    const radius = px(getComputedStyle(element).borderTopLeftRadius)
    return [{ element, from, scale: from.width / width, radius, x: 0, y: 0 }]
  })
  const top = Math.min(
    box.top,
    ...attached.map((each) => each.element.getBoundingClientRect().top)
  )
  const view = scroller.getBoundingClientRect()
  const startScroll = scroller.scrollTop
  const scrollEnd = () =>
    Math.max(
      0,
      Math.min(
        scrollTo?.() ?? startScroll,
        scroller.scrollHeight - scroller.clientHeight
      )
    )
  const rise = scrollEnd() - startScroll
  const textHeight =
    box.height - padTop - px(style.paddingBottom) - px(style.borderBottomWidth)
  const textWidth =
    box.width - padLeft - px(style.paddingRight) - px(style.borderRightWidth)
  const landing = dock?.getBoundingClientRect().top ?? view.bottom
  if (
    textHeight > px(style.lineHeight) + 1 ||
    origin.x < view.left ||
    origin.x + textWidth > view.right ||
    origin.y < view.top ||
    origin.y + textHeight > view.bottom ||
    top - rise < view.top ||
    box.bottom - rise > landing ||
    box.left < view.left ||
    box.right > view.right
  )
    return null

  const input = dock?.querySelector("textarea")
  // The outgoing text still covers the first line for the first few frames.
  const hint = input?.animate(
    [
      { "--send-placeholder-opacity": 0 },
      { "--send-placeholder-opacity": 0, offset: 0.18 },
      { "--send-placeholder-opacity": 1, offset: 0.58 },
    ],
    SEND_S * 1000
  )
  // A message sent into a turn in progress opens its space gradually, not in one frame.
  const row = bubble.parentElement!
  const below: HTMLElement[] = []
  for (
    let next = row.nextElementSibling;
    message && next;
    next = next.nextElementSibling
  )
    below.push(next as HTMLElement)
  const room = row.offsetHeight + px(getComputedStyle(row).marginBlockEnd)
  // The fill reaches left to where the draft's box began, clipped to the bubble (index.css). Reaching right would
  // scroll the view sideways.
  const reach = Math.max(0, box.left - (origin.x - padLeft))
  bubble.style.setProperty("--send-reach", `${reach}px`)
  bubble.style.setProperty("--send-radius", style.borderTopRightRadius)
  for (const each of [bubble, ...attached.map((one) => one.element)])
    each.setAttribute("data-sending", "")
  for (const each of attached) each.element.style.transformOrigin = "0 0"
  const started = performance.now()
  let x = 0
  let y = 0
  let scrolled = startScroll
  let frame = 0

  function paint(now: number) {
    // The bubble and its fill overshoot slightly (p). The scroll and the rows below stop at the end (q).
    const p = spring(now - started, SEND_S, BOUNCE)
    const q = Math.min(p, 1)
    const at = bubble.getBoundingClientRect()
    const end = scrollEnd()
    // Re-read each frame, since a reply growing above moves it.
    const restX = at.left - x + padLeft
    const restY = at.top - y + padTop + scroller.scrollTop - end
    const rests = attached.map((each) => {
      const place = each.element.getBoundingClientRect()
      return {
        x: place.left - each.x,
        y: place.top - each.y + scroller.scrollTop - end,
      }
    })
    const restRight = at.right - x
    if (scrollTo) scroller.scrollTop = startScroll + (end - startScroll) * q
    scrolled = scroller.scrollTop
    // Springs from the draft to its rest, however the scroll has moved it.
    x = (origin.x - restX) * (1 - p)
    y = (origin.y - restY) * (1 - p) + scrolled - end
    bubble.style.translate = `${x}px ${y}px`
    // The fill's left edge follows the text. Its right edge moves from the draft's edge to the bubble's and stays.
    bubble.style.setProperty("--send-x", `${x}px`)
    bubble.style.setProperty(
      "--send-right",
      `${Math.max(0, (restRight - origin.right) * (1 - q))}px`
    )
    for (const each of below)
      each.style.transform = `translateY(${-room * (1 - q)}px)`
    attached.forEach((each, index) => {
      const scale = each.scale + (1 - each.scale) * p
      each.x = (each.from.x - rests[index].x) * (1 - p)
      each.y = (each.from.y - rests[index].y) * (1 - p) + scrolled - end
      each.element.style.translate = `${each.x}px ${each.y}px`
      each.element.style.scale = String(scale)
      if (each.radius)
        each.element.style.borderRadius = `${each.radius / scale}px`
    })
  }

  function stop() {
    cancelAnimationFrame(frame)
    hint?.cancel()
    for (const property of [
      "translate",
      "--send-reach",
      "--send-radius",
      "--send-x",
      "--send-right",
    ])
      bubble.style.removeProperty(property)
    bubble.removeAttribute("data-sending")
    for (const each of below) each.style.removeProperty("transform")
    for (const { element } of attached) {
      for (const property of [
        "translate",
        "scale",
        "transform-origin",
        "border-radius",
      ])
        element.style.removeProperty(property)
      element.removeAttribute("data-sending")
    }
  }

  function advance(now: number) {
    // If the bubble is gone or the user scrolled, jump to where it lands.
    if (!bubble.isConnected || Math.abs(scroller.scrollTop - scrolled) > 1)
      return stop()
    paint(now)
    if (now - started < SETTLE_MS) frame = requestAnimationFrame(advance)
    else stop()
  }

  paint(started)
  frame = requestAnimationFrame(advance)
  return stop
}

/** A sent bubble that cannot move from the draft fades in where it lands. */
export function fadeSentMessage(message: HTMLElement) {
  const fade = message.animate([{ opacity: 0, offset: 0 }], {
    duration: 150,
    easing: "ease-out",
  })
  return () => fade.cancel()
}
