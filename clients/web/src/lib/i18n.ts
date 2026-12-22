import { store } from "@/lib/store"
import { en } from "@/locales/en"
import { zhHant, type Messages } from "@/locales/zh-Hant"

// 繁體中文 unless 設定 > 一般 chose another or "auto" (the browser's), stored in this browser. Components read strings
// with useT, which re-renders on a change; other code uses t(), as of when it runs.

const MESSAGES = { "zh-Hant": zhHant, en } satisfies Record<string, Messages>

type Locale = keyof typeof MESSAGES

/** So a search finds a string in any language, whichever is shown. */
export const everyLanguage = (word: (messages: Messages) => string) =>
  Object.values(MESSAGES).map(word)
export type Language = "auto" | Locale

/** Each named in its own language. */
export const LANGUAGES: { id: Locale; name: string }[] = [
  { id: "zh-Hant", name: "繁體中文" },
  { id: "en", name: "English" },
]

const KEY = "language"

/** The browser's first supported language, else English. */
function detect(): Locale {
  for (const tag of navigator.languages) {
    if (/^zh\b/i.test(tag)) return "zh-Hant"
    if (/^en\b/i.test(tag)) return "en"
  }
  return "en"
}

function stored(): Language {
  try {
    const language = localStorage.getItem(KEY)
    return language === "auto" || (language && language in MESSAGES)
      ? (language as Language)
      : "zh-Hant"
  } catch {
    return "zh-Hant"
  }
}

function applied(language: Language) {
  const locale = language === "auto" ? detect() : language
  document.documentElement.lang = locale
  return { language, locale }
}

const chosen = store(applied(stored()))
addEventListener("languagechange", () => {
  if (chosen.get().language === "auto") chosen.set(applied("auto"))
})
addEventListener("storage", (event) => {
  if (event.key === KEY || event.key === null) chosen.set(applied(stored()))
})

export function setLanguage(language: Language) {
  try {
    if (language === "zh-Hant") localStorage.removeItem(KEY)
    else localStorage.setItem(KEY, language)
  } catch {
    // Not stored; the choice holds until reload.
  }
  chosen.set(applied(language))
}

export const useLanguage = chosen.use

export function useT(): Messages {
  return MESSAGES[useLanguage().locale]
}

export const t = (): Messages => MESSAGES[chosen.get().locale]

/** For Intl, as of when it runs. */
export const locale = (): Locale => chosen.get().locale
