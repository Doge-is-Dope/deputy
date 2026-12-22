import { useSyncExternalStore } from "react"

import { openRun, projectFromHash, runFromHash } from "@/lib/route"

function subscribeHash(onChange: () => void) {
  window.addEventListener("hashchange", onChange)
  return () => window.removeEventListener("hashchange", onChange)
}

/** The open run from the URL (lib/route.ts), and a function to open another. */
export function useOpenRun(): [string | null, (run: string | null) => void] {
  return [useSyncExternalStore(subscribeHash, runFromHash), openRun]
}

export function useOpenProject(): string | null {
  return useSyncExternalStore(subscribeHash, projectFromHash)
}
