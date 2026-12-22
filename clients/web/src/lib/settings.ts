import { store } from "@/lib/store"

// Connects lines in the conversation to the settings dialog, which lives in the sidebar.
type OpenedSettings = {
  open: boolean
  page: string | null
  item: string | null
}
const settings = store<OpenedSettings>({
  open: false,
  page: null,
  item: null,
})

/** From anywhere, at a page (default: the last seen) and an item on it. */
export function openSettings(
  page: string | null = null,
  item: string | null = null
) {
  settings.set({ open: true, page, item })
}

export function closeSettings() {
  settings.set({ ...settings.get(), open: false })
}

export const useOpenedSettings = settings.use
