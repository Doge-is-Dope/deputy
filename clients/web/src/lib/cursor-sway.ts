import { reducedMotion } from "@/lib/motion"

// A pendulum about the tip: AMPLITUDE degrees each way, a full swing per PERIOD seconds, while the pointer slides.
// It swings out over SWING_IN ms and returns upright over SETTLE ms.
const AMPLITUDE = 8
const PERIOD = 1.6
const SWING_IN = 600
const SETTLE = 160

const easeOut = (x: number) => 1 - (1 - x) ** 3

/** Swings the pointer about its tip (the origin) while `set(true)`. Reduced motion keeps it upright. */
export function createCursorSway(element: HTMLElement) {
  let on = false
  let level = 0 // fraction of AMPLITUDE
  let from = 0 // level at the last swing or settle call
  let since = 0
  let swung = 0 // paused while settling, so it returns without a jerk
  let last = 0
  let frame = 0
  let visible = true

  const draw = (now: number) => {
    const progress = Math.min(
      Math.max((now - since) / (on ? SWING_IN : SETTLE), 0),
      1
    )
    level = from + ((on ? 1 : 0) - from) * easeOut(progress)
    if (on) swung += Math.min(Math.max(now - last, 0), 50) / 1000
    last = now
    if (!on && progress === 1) {
      frame = 0
      swung = 0
      element.style.rotate = ""
      return
    }
    element.style.rotate = `${level * AMPLITUDE * Math.sin((2 * Math.PI * swung) / PERIOD)}deg`
    frame = requestAnimationFrame(draw)
  }

  const observer = new IntersectionObserver(([entry]) => {
    if (visible === entry.isIntersecting) return
    visible = entry.isIntersecting
    if (!visible) {
      cancelAnimationFrame(frame)
      frame = 0
    } else if (on || level > 0) {
      // Time spent hidden doesn't count.
      const now = performance.now()
      since += now - last
      last = now
      frame ||= requestAnimationFrame(draw)
    }
  })
  observer.observe(element)

  return {
    set(next: boolean) {
      next &&= !reducedMotion()
      if (next === on) return
      on = next
      from = level
      since = last = performance.now()
      if (visible) frame ||= requestAnimationFrame(draw)
    },
    dispose() {
      cancelAnimationFrame(frame)
      observer.disconnect()
      element.style.rotate = ""
    },
  }
}
