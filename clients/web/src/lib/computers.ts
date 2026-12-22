// The computers settings page's rules that need no page: what a form sends, and how a refusal is worded.

import {
  ApiError,
  type ComputerFields,
  type ComputerReason,
  type SavedComputer,
} from "@/lib/api"
import type { Messages } from "@/locales/zh-Hant"

/** What the form holds. Secrets start empty: a saved one is never sent back. */
export type Draft = {
  name: string
  address: string
  username: string
  domain: string
  password: string
  tools_url: string
}

/** What saving a draft sends: a new computer is a remote Windows one, a saved one keeps its kind; an empty secret is
 * left out (kept). */
export function fieldsOf(
  draft: Draft,
  computer?: SavedComputer
): ComputerFields {
  const { password, tools_url, ...fields } = draft
  return {
    ...fields,
    kind: computer?.kind ?? "rdp",
    ...(password ? { password } : {}),
    ...(tools_url ? { tools_url } : {}),
  }
}

/** Whether `text` is shaped like a Windows Tools code: https://token@host[:port]/ and the certificate's 64-digit
 * fingerprint (native/mcp.py), so a typo is caught before the runtime answers in English. */
export function isToolsCode(text: string): boolean {
  let url: URL
  try {
    url = new URL(text.trim())
  } catch {
    return false
  }
  return (
    url.protocol === "https:" &&
    !!url.hostname &&
    !!url.username &&
    /^[0-9a-f]{64}$/.test(url.pathname.replace(/^\/+|\/+$/g, "").toLowerCase())
  )
}

/** A reason code in the page's words, or null if the page doesn't know it. */
export function wordOf(
  words: Messages["settings"]["computer"],
  reason: string
): string | null {
  return Object.hasOwn(words.reasons, reason)
    ? words.reasons[reason as ComputerReason]
    : null
}

/** Why a request was refused, in the page's words, if the runtime gave a reason the page knows; else null. */
export function reasonOf(
  words: Messages["settings"]["computer"],
  error: unknown
): string | null {
  if (!(error instanceof ApiError) || !error.reason) return null
  if (error.reason === "desktop") return words.busy
  if (error.reason === "conversation") return null
  return wordOf(words, error.reason)
}

/** An error's own text. */
export const textOf = (error: unknown) =>
  error instanceof Error ? error.message : String(error)

/** Why a request failed, in the page's words if it can, else the error's own text. */
export const failureText = (
  words: Messages["settings"]["computer"],
  error: unknown
) => reasonOf(words, error) ?? textOf(error)

/** A failed connection in one line, for its tooltip: why, in the page's words if known, then the raw text's first line
 * (a failed start's text goes on with the desktop's last log lines). */
export const failureLine = (
  words: Messages["settings"]["computer"],
  { why, text }: { why: string | null; text: string }
) => [why, text.split("\n")[0]].filter(Boolean).join(" · ") || words.failed
