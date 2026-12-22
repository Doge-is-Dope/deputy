import { useEffect, useState } from "react"

/** Returns [on screen until its `ms` exit ends, on its way out]. Reopening mid-exit keeps it. */
export function usePresence(open: boolean, ms: number) {
  const [mounted, setMounted] = useState(open)
  if (open && !mounted) setMounted(true)
  useEffect(() => {
    if (open || !mounted) return
    const timer = window.setTimeout(() => setMounted(false), ms)
    return () => window.clearTimeout(timer)
  }, [open, mounted, ms])
  return [mounted, mounted && !open] as const
}
