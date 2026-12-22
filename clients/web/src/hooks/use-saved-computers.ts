import { useEffect, useSyncExternalStore } from "react"

import { api, type SavedComputer } from "@/lib/api"
import { store } from "@/lib/store"

type Saved = {
  saved: SavedComputer[] | null
  failed: boolean
}

// One list, so the composer's @ and the settings page show the same computers.
const state = store<Saved>({ saved: null, failed: false })

/** If the runtime can't be reached, the list keeps what it had. */
function reload() {
  api.computers().then(
    ({ items }) => state.set({ saved: items, failed: false }),
    () => state.set({ ...state.get(), failed: true })
  )
}

/** Null until loaded; the first caller to mount loads them. */
export function useSavedComputers(): Saved & { reload: () => void } {
  const { saved, failed } = useSyncExternalStore(state.subscribe, state.get)
  useEffect(() => {
    if (state.get().saved === null) reload()
  }, [])
  return { saved, failed, reload }
}
