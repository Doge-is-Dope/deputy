// Shortcuts use ⌘ on a Mac and Ctrl elsewhere.
export const MAC = /Mac|iPhone|iPad/.test(navigator.platform)

export const ENTER_KEYCAP = MAC ? "⏎" : "Enter"

export const MOD_KEYCAP = MAC ? "⌘" : "Ctrl"

/** With ⌘ (Ctrl off a Mac). */
export type Shortcut = { key: string; shift?: boolean }

/** In a Mac menu's order: "⌘ B", "⇧ ⌘ O", "Ctrl Shift O". */
export function shortcutLabel({ key, shift }: Shortcut) {
  const name = key.toUpperCase()
  if (MAC) return shift ? `⇧ ⌘ ${name}` : `⌘ ${name}`
  return shift ? `Ctrl Shift ${name}` : `Ctrl ${name}`
}

/** aria-keyshortcuts form: "Meta+Shift+O". */
export const shortcutAria = ({ key, shift }: Shortcut) =>
  [MAC ? "Meta" : "Control", shift && "Shift", key.toUpperCase()]
    .filter(Boolean)
    .join("+")

/** Exactly: ⇧ only if the shortcut has it, and no ⌥. */
export const isShortcut = (
  event: KeyboardEvent,
  { key, shift = false }: Shortcut
) =>
  (MAC ? event.metaKey : event.ctrlKey) &&
  !event.altKey &&
  event.shiftKey === shift &&
  event.key.toLowerCase() === key.toLowerCase()

/** Keys for an input method (Chinese input) are left to it. Safari's confirming Enter has isComposing false but
 * keyCode 229. */
export const isComposing = (event: KeyboardEvent) =>
  event.isComposing || event.keyCode === 229
