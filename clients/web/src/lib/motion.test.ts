import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { iconMotion, spring } from "./motion"

describe("spring", () => {
  it("starts at rest", () => {
    expect(spring(0, 0.3, 0.2)).toBe(0)
    expect(spring(-10, 0.3, 0.2)).toBe(0)
  })

  it("goes a little past the end with a bounce, then settles", () => {
    const path = Array.from({ length: 46 }, (_, i) => spring(i * 10, 0.3, 0.2))
    expect(Math.max(...path)).toBeGreaterThan(1.01)
    expect(Math.max(...path)).toBeLessThan(1.03)
    expect(Math.abs(spring(450, 0.3, 0.2) - 1)).toBeLessThan(0.001)
  })

  it("never passes the end without one", () => {
    for (let ms = 0; ms <= 600; ms += 5)
      expect(spring(ms, 0.3, 0)).toBeLessThanOrEqual(1)
    expect(spring(450, 0.3, 0)).toBeGreaterThan(0.99)
  })
})

describe("an icon's motion as a mouse comes over its control", () => {
  // A control holding an icon whose part moves: what the part was asked to animate.
  function control(running: string[] = []) {
    const animate = vi.fn()
    const part = {
      dataset: {},
      animate,
      getAnimations: () => running.map((id) => ({ id })),
    }
    const svg = { dataset: { motion: "gear" }, querySelector: () => part }
    const currentTarget = {
      dataset: {},
      querySelector: () => svg,
    } as unknown as Element
    return { animate, currentTarget }
  }

  beforeEach(() => {
    vi.stubGlobal("matchMedia", () => ({ matches: false }))
  })
  afterEach(() => vi.unstubAllGlobals())

  it("moves its part on a mouse's first move over the control, and again only after it left", () => {
    const { animate, currentTarget } = control()
    const move = { currentTarget, pointerType: "mouse" }
    iconMotion.onPointerMove(move)
    iconMotion.onPointerMove(move)
    expect(animate).toHaveBeenCalledTimes(1)
    iconMotion.onPointerLeave({ currentTarget })
    iconMotion.onPointerMove(move)
    expect(animate).toHaveBeenCalledTimes(2)
  })

  it("stays still for a finger, or a part moving already", () => {
    const touched = control()
    iconMotion.onPointerMove({
      currentTarget: touched.currentTarget,
      pointerType: "touch",
    })
    expect(touched.animate).not.toHaveBeenCalled()
    const moving = control(["icon-motion"])
    iconMotion.onPointerMove({
      currentTarget: moving.currentTarget,
      pointerType: "mouse",
    })
    expect(moving.animate).not.toHaveBeenCalled()
  })

  it("stays still where less motion is asked for", () => {
    vi.stubGlobal("matchMedia", () => ({ matches: true }))
    const { animate, currentTarget } = control()
    iconMotion.onPointerMove({ currentTarget, pointerType: "mouse" })
    expect(animate).not.toHaveBeenCalled()
  })
})
