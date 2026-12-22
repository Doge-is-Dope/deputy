/** Read when an animation starts. */
export const reducedMotion = () =>
  matchMedia("(prefers-reduced-motion: reduce)").matches

export const EASE_OUT = "cubic-bezier(0.23, 1, 0.32, 1)" // --ease-out
// From a peak back to rest: slow to leave it, quick to land.
export const EASE_SETTLE = "cubic-bezier(0.45, 0, 0.2, 1)"
const OVERSHOOT = "cubic-bezier(0.34, 1.56, 0.64, 1)" // --ease-overshoot
// Names an icon's own motion, apart from its button's transitions (such as the rail's gear growing in).
const ICON_MOTION = "icon-motion"

function nudge(
  el: Element,
  prop: "translate" | "rotate",
  to: string,
  ms: number
) {
  return el.animate(
    [
      { [prop]: "none", easing: EASE_OUT },
      { [prop]: to, offset: 0.4, easing: EASE_SETTLE },
      { [prop]: "none" },
    ],
    { duration: ms, id: ICON_MOTION }
  )
}

// Each moves its icon's data-part: the pen writes, the lens looks, the gear turns one lobe (landing as it began).
// Never the svg itself: a turning svg re-layouts the page's layers every frame.
const ICON_MOTIONS: Record<string, (part: SVGElement) => void> = {
  compose: (pen) => nudge(pen, "translate", "-1.3px 1.3px", 420),
  search: (lens) => nudge(lens, "rotate", "-14deg", 460),
  gear: (gear) =>
    gear.animate([{ rotate: "0deg" }, { rotate: "60deg" }], {
      duration: 640,
      easing: OVERSHOOT,
      id: ICON_MOTION,
    }),
}

/** Props that move a control's data-motion icon once on hover. Triggers on the first pointer move, since a page
 * changing under a resting pointer (a dialog closing) also fires enter. Again only after the pointer leaves. */
export const iconMotion = {
  onPointerMove(event: { currentTarget: Element; pointerType: string }) {
    const { dataset } = event.currentTarget as HTMLElement
    if (event.pointerType !== "mouse" || "iconMoved" in dataset) return
    dataset.iconMoved = ""
    if (reducedMotion()) return
    const svg =
      event.currentTarget.querySelector<SVGSVGElement>("svg[data-motion]")
    const motion = svg && ICON_MOTIONS[svg.dataset.motion ?? ""]
    const part = svg?.querySelector<SVGElement>("[data-part]")
    if (!motion || !part) return
    if (part.getAnimations().some((a) => a.id === ICON_MOTION)) return
    motion(part)
  },
  onPointerLeave(event: { currentTarget: Element }) {
    delete (event.currentTarget as HTMLElement).dataset.iconMoved
  },
}

/** Progress from 0 toward 1 after `ms`. `duration`: seconds until it looks settled; `bounce`: overshoot (0 none). */
export function spring(ms: number, duration: number, bounce: number) {
  if (ms <= 0) return 0
  const t = ms / 1000
  const w = (2 * Math.PI) / duration
  const damping = 1 - bounce
  if (damping >= 1) return 1 - Math.exp(-w * t) * (1 + w * t)
  const wd = w * Math.sqrt(1 - damping ** 2)
  return (
    1 -
    Math.exp(-damping * w * t) *
      (Math.cos(wd * t) + ((damping * w) / wd) * Math.sin(wd * t))
  )
}
