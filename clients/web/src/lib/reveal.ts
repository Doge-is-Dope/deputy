// How often a reply being written may grow.
export const STEP_MS = 50
// A character's fade-in (index.css reply-char-in).
export const FADE_MS = 700
// Each batch's weight in the arrival rate. Batches closer than MIN_GAP_MS count as that far apart, so two in one
// poll don't spike it.
const ARRIVAL_WEIGHT = 0.1
const MIN_GAP_MS = 10
// The slowest backlog rate, in characters a second.
const MIN_RATE = 1

/** Reveals at a smoothed arrival rate, adjusted to drain the backlog. Times are performance.now() ms. */
export class Pace {
  shown: number
  /** Characters a second. */
  rate = MIN_RATE
  private received: number
  private arrived: number | null = null
  private stepped: number | null = null
  private carry = 0

  constructor(shown: number) {
    this.shown = shown
    this.received = shown
  }

  /** Returns how many of `length` characters to show at `now`. Once `written`, the rest goes at the current pace. */
  step(length: number, now: number, written = false): number {
    const added = length - this.received
    this.received = length
    if (added > 0) {
      // The first batch sets the rate to its size per second; later ones move it toward theirs.
      this.rate =
        this.arrived === null
          ? added
          : Math.max(
              MIN_RATE,
              ARRIVAL_WEIGHT *
                ((added * 1000) / Math.max(now - this.arrived, MIN_GAP_MS)) +
                (1 - ARRIVAL_WEIGHT) * this.rate
            )
      this.arrived = now
    }
    // Per STEP_MS, the rate slows while the backlog would take under 0.5 s, speeds up above, more past ~1 s. Once
    // written, it never slows.
    const elapsed = this.stepped === null ? 0 : (now - this.stepped) / 1000
    this.stepped = now
    const backlog = length - this.shown
    for (let lean = 0; lean < (elapsed * 1000) / STEP_MS; lean++) {
      const before = this.rate
      if (backlog > 0 && backlog < this.rate * 1.5)
        this.rate = (backlog + this.rate * 1.5) / 2
      if (backlog > this.rate / 1.2) this.rate = (backlog + this.rate / 1.2) / 2
      if (written) this.rate = Math.max(before, this.rate)
    }
    this.rate = Math.max(MIN_RATE, this.rate)
    const due = elapsed * this.rate + this.carry
    const whole = Math.floor(due)
    this.carry = due - whole
    this.shown = Math.min(length, this.shown + whole)
    // Once caught up, waiting for more text doesn't count.
    if (this.shown >= length) {
      this.stepped = null
      this.carry = 0
    }
    return this.shown
  }
}

/** Cut near count without splitting a UTF-16 surrogate pair. */
export function cut(text: string, count: number): number {
  const code = text.charCodeAt(count - 1)
  return code >= 0xd800 && code <= 0xdbff ? count + 1 : count
}

/** How much of text to show once it changed under what was shown, as when a citation comes in among written words:
 * as much as is left to show stays to come, so what came in among shows at once and the rest goes on at the pace. */
export function kept(before: string, shown: number, after: string): number {
  return cut(after, Math.max(0, after.length - (before.length - shown)))
}
