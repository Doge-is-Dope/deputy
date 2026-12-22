import { type CSSProperties } from "react"

import { store } from "@/lib/store"
import {
  DEFAULT_THEME,
  takeoverOf,
  type Preset,
  type Seed,
  type Variant,
} from "@/lib/themes"

// Light or dark (the system's unless chosen) and a theme for each: three colors (lib/themes.ts) and its preset.
// Kept in this browser and set on <html> as data-mode, --theme-surface/-ink/-accent (index.css derives the rest) and
// --takeover. index.html sets the colors before the first paint so nothing flashes.

export type Mode = "system" | "light" | "dark"

export type { Seed, Variant }

type ThemeChoice = Seed & { id: string }

export type ColorRole = keyof Seed

const HEX = /^#[0-9a-f]{6}$/

const systemDark = matchMedia("(prefers-color-scheme: dark)")

const defaultChoice = (variant: Variant): ThemeChoice => ({
  id: DEFAULT_THEME.id,
  ...DEFAULT_THEME[variant],
})

const isChoice = (value: unknown): value is ThemeChoice => {
  const choice = value as ThemeChoice | null
  return (
    typeof choice?.id === "string" &&
    [choice.surface, choice.ink, choice.accent].every(
      (color) => typeof color === "string" && HEX.test(color)
    )
  )
}

function read(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function write(key: string, value: string | null) {
  try {
    if (value === null) localStorage.removeItem(key)
    else localStorage.setItem(key, value)
  } catch {
    // Not stored; the choice holds until reload.
  }
}

function storedTheme(variant: Variant): ThemeChoice {
  try {
    const value = JSON.parse(read(`theme-${variant}`) ?? "null")
    if (isChoice(value)) return value
  } catch {
    // Not a valid theme, so the default stands.
  }
  return defaultChoice(variant)
}

/** Applies the choices to <html>, resolving "system" to the system's mode. */
function applied(mode: Mode, themes: Record<Variant, ThemeChoice>) {
  const resolved: Variant =
    mode === "system" ? (systemDark.matches ? "dark" : "light") : mode
  const root = document.documentElement
  // Switch in one frame (index.css): styles are computed once with transitions off, so none starts after.
  root.dataset.themeChanging = ""
  root.dataset.mode = resolved
  for (const [name, value] of Object.entries(
    themeStyle(themes[resolved], resolved)
  ))
    root.style.setProperty(name, value)
  void getComputedStyle(root).color
  delete root.dataset.themeChanging
  return { mode, resolved, themes }
}

function stored() {
  const mode = read("mode")
  return applied(mode === "light" || mode === "dark" ? mode : "system", {
    light: storedTheme("light"),
    dark: storedTheme("dark"),
  })
}

const appearance = store(stored())
const apply = (mode: Mode, themes: Record<Variant, ThemeChoice>) =>
  appearance.set(applied(mode, themes))

systemDark.addEventListener("change", () =>
  apply(appearance.get().mode, appearance.get().themes)
)
addEventListener("storage", (event) => {
  if (
    event.key === null ||
    event.key === "mode" ||
    event.key.startsWith("theme-")
  )
    appearance.set(stored())
})

/** For <html> or a subtree drawn in another theme. */
export function seedStyle(seed: Seed) {
  return {
    "--theme-surface": seed.surface,
    "--theme-ink": seed.ink,
    "--theme-accent": seed.accent,
  } as CSSProperties & Record<string, string>
}

/** The three colors plus the theme's takeover color. */
export function themeStyle(choice: ThemeChoice, variant: Variant) {
  return {
    ...seedStyle(choice),
    "--takeover": takeoverOf(choice.id, variant),
  } as CSSProperties & Record<string, string>
}

export function setMode(mode: Mode) {
  write("mode", mode === "system" ? null : mode)
  apply(mode, appearance.get().themes)
}

function setChoice(variant: Variant, choice: ThemeChoice) {
  const atDefault = isDefault(choice, variant)
  write(`theme-${variant}`, atDefault ? null : JSON.stringify(choice))
  const { mode, themes } = appearance.get()
  apply(mode, { ...themes, [variant]: choice })
}

export function setTheme(variant: Variant, preset: Preset) {
  setChoice(variant, { id: preset.id, ...preset[variant] })
}

/** Changes one color; the theme keeps its name. */
export function setColor(variant: Variant, role: ColorRole, color: string) {
  const value = color.toLowerCase()
  if (!HEX.test(value)) return
  setChoice(variant, { ...appearance.get().themes[variant], [role]: value })
}

function isDefault(choice: ThemeChoice, variant: Variant) {
  const start = defaultChoice(variant)
  return (
    choice.id === start.id &&
    choice.surface === start.surface &&
    choice.ink === start.ink &&
    choice.accent === start.accent
  )
}

export const useAppearance = appearance.use
