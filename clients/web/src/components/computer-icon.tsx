import { cn } from "cn"

import { MonitorIcon } from "@/components/icons"

/** A computer's icon where a message names it: a screen on a 20px tile with a soft gradient of two hues derived from
 * its id, so each computer keeps its own colors and two rarely share them. */
export function ComputerIcon({
  id,
  className,
}: {
  id: string
  className?: string
}) {
  const [from, to] = hues(id)
  return (
    <span
      aria-hidden
      className={cn(
        "inline-flex size-5 shrink-0 items-center justify-center rounded-xs text-white",
        className
      )}
      style={{
        backgroundImage: `linear-gradient(135deg, oklch(0.78 0.12 ${from}), oklch(0.74 0.13 ${to}))`,
      }}
    >
      <MonitorIcon className="size-3.5" />
    </span>
  )
}

/** Two nearby hues derived from `id` (FNV-1a), like blue and pink: one family of colors per computer. */
function hues(id: string): [number, number] {
  let hash = 2166136261
  for (const char of id) hash = Math.imul(hash ^ char.charCodeAt(0), 16777619)
  const first = (hash >>> 0) % 360
  return [first, (first + 60 + ((hash >>> 9) % 40)) % 360]
}
