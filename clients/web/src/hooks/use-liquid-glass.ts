import { useEffect } from "react"

import { drawLens, LENSED, type Lens } from "@/lib/liquid-glass"
import { store } from "@/lib/store"

// Drawn once, at the first idle after a request. One shared lens, so a shader hot reload shows everywhere.
const lens = store<Lens | null>(null)
const useLens = lens.use
let drawing = false

function draw() {
  if (drawing) return
  drawing = true
  requestIdleCallback(() => lens.set(drawLens()))
}

/** The lens (lib/liquid-glass.ts). Null until drawn, and in browsers that can't bend the backdrop. */
export function useLiquidGlass(): Lens | null {
  const drawn = useLens()
  useEffect(() => {
    if (LENSED && !drawn) draw()
  }, [drawn])
  return drawn
}
