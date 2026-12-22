import { useState } from "react"

/** Whole seconds that never go back, though the runtime's whole-second count of the user's turn can shave a
 * fraction off the estimate. */
export function useWorked(seconds: number, task: string) {
  const whole = Math.round(seconds)
  const [most, setMost] = useState({ task, whole })
  const same = most.task === task
  if (!same || whole > most.whole) setMost({ task, whole })
  return same ? Math.max(most.whole, whole) : whole
}
