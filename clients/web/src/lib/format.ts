import type { ComponentType, SVGProps } from "react"

import type { Cost, DesktopStatus, ErrorCode, Status } from "@/lib/api"
import { locale, t } from "@/lib/i18n"
import {
  CheckCircleIcon,
  ClickIcon,
  ClockIcon,
  CursorPositionIcon,
  DragIcon,
  HandIcon,
  KeyboardIcon,
  PencilIcon,
  PlanIcon,
  PointerIcon,
  QuestionIcon,
  ScreenshotIcon,
  ScrollIcon,
  TerminalIcon,
  ToolIcon,
  ZoomInIcon,
} from "@/components/icons"

type Icon = ComponentType<SVGProps<SVGSVGElement>>
type Args = Record<string, unknown>

const held = (args: Args) =>
  typeof args.text === "string" && args.text ? `${args.text} + ` : ""
const clip = (text: string, length = 80) =>
  text.length > length ? `${text.slice(0, length)}…` : text
// Keys as keyboards label them: "ctrl+shift+s" → Ctrl+Shift+S.
const KEY_NAMES: Record<string, string> = {
  ctrl: "Ctrl",
  alt: "Alt",
  shift: "Shift",
  win: "Win",
  cmd: "Cmd",
  esc: "Esc",
  pgup: "PgUp",
  pgdn: "PgDn",
}
const keys = (text: unknown) =>
  String(text ?? "")
    .split("+")
    .map(
      (key) =>
        KEY_NAMES[key.toLowerCase()] ??
        key.charAt(0).toUpperCase() + key.slice(1)
    )
    .join("+")

/** A few words and an icon. Coordinates mean nothing to readers, so where is left to the marked screenshot. */
export function describeAction(
  tool: string,
  args: Args,
  say = t().actions
): { icon: Icon; label: string } {
  if (tool in say.clicks) {
    return {
      icon: ClickIcon,
      label: `${held(args)}${say.clicks[tool]}`,
    }
  }
  switch (tool) {
    case "screenshot":
      return { icon: ScreenshotIcon, label: say.screenshot }
    case "zoom":
      return { icon: ZoomInIcon, label: say.zoom }
    case "left_click_drag":
      return {
        icon: DragIcon,
        label: say.drag,
      }
    case "mouse_move":
      return { icon: PointerIcon, label: say.move }
    case "left_mouse_down":
      return { icon: ClickIcon, label: say.mouseDown }
    case "left_mouse_up":
      return { icon: ClickIcon, label: say.mouseUp }
    case "cursor_position":
      return { icon: CursorPositionIcon, label: say.cursorPosition }
    case "scroll":
      return {
        icon: ScrollIcon,
        label: `${held(args)}${say.scroll(String(args.scroll_direction), args.scroll_amount ?? 3)}`,
      }
    case "type":
      return {
        icon: PencilIcon,
        label: say.type(clip(String(args.text ?? "")).replace(/\r?\n/g, " ↵ ")),
      }
    case "key": {
      const repeat = Number(args.repeat ?? 1) > 1 ? ` ×${args.repeat}` : ""
      return { icon: KeyboardIcon, label: say.key(keys(args.text), repeat) }
    }
    case "hold_key":
      return {
        icon: KeyboardIcon,
        label: say.holdKey(keys(args.text), args.duration),
      }
    case "wait":
      return { icon: ClockIcon, label: say.wait(args.duration ?? 2) }
    case "computer_batch": {
      const steps = Array.isArray(args.actions) ? (args.actions as Args[]) : []
      return {
        icon: steps.length
          ? describeAction(String(steps[0].action), steps[0], say).icon
          : ToolIcon,
        label:
          steps
            .map((step) => describeAction(String(step.action), step, say).label)
            .join(" → ") || tool,
      }
    }
    case "request_takeover":
      return {
        icon: HandIcon,
        label: say.requestTakeover(String(args.reason ?? "")),
      }
    // A Windows command (tools/native.py), by its first line.
    case "run_command": {
      const first = String(args.command ?? "")
        .trim()
        .split("\n")[0]
      return { icon: TerminalIcon, label: clip(first) || tool }
    }
    // The coding agent's tools (tools/coding.py).
    case "bash": {
      const first = String(args.script ?? "")
        .trim()
        .split("\n")[0]
      return { icon: TerminalIcon, label: first || say.code.run }
    }
    case "write_file":
      return {
        icon: PencilIcon,
        label: say.code.write(String(args.path ?? "")),
      }
    case "view_image":
      return {
        icon: ScreenshotIcon,
        label: say.code.view(String(args.path ?? "")),
      }
    case "read_blackboard":
      return { icon: PlanIcon, label: say.plan.read }
    case "finish_step":
      return { icon: CheckCircleIcon, label: say.plan.finished }
    case "ask":
      return { icon: QuestionIcon, label: String(args.question ?? "") }
    default:
      return { icon: ToolIcon, label: tool }
  }
}

const KINDS: Record<string, keyof ReturnType<typeof t>["actions"]["kinds"]> = {
  left_click: "click",
  right_click: "click",
  middle_click: "click",
  double_click: "click",
  triple_click: "click",
  left_click_drag: "drag",
  left_mouse_down: "drag",
  left_mouse_up: "drag",
  mouse_move: "move",
  screenshot: "look",
  zoom: "look",
  cursor_position: "look",
  type: "type",
  key: "key",
  hold_key: "key",
  scroll: "scroll",
  wait: "wait",
  request_takeover: "takeover",
  bash: "run",
  write_file: "write",
  view_image: "view",
  read_blackboard: "plan",
}

/** Each kind once, in order of first appearance: "點擊、輸入文字、按鍵". Batched actions count. */
export function describeActions(calls: { tool: string; args: Args }[]) {
  const say = t().actions
  const kinds = new Set(
    calls.flatMap(({ tool, args }) =>
      (tool === "computer_batch" && Array.isArray(args.actions)
        ? (args.actions as Args[]).map((action) => String(action.action))
        : [tool]
      ).map((name) => (name in KINDS ? say.kinds[KINDS[name]] : name))
    )
  )
  return say.kindList([...kinds])
}

function afterFirstLine(text: string) {
  const end = text.indexOf("\n")
  return end < 0 ? "" : text.slice(end + 1)
}

/** Coding steps only. Exit code 0 is omitted. A failed command's first line is its error, shown separately. */
export function stepCode(
  tool: string,
  args: Args,
  output?: string,
  failed = false
): { code: string; output: string } | null {
  switch (tool) {
    case "bash":
      return {
        code: String(args.script ?? ""),
        output: (failed
          ? afterFirstLine(output ?? "")
          : (output ?? "").replace(/^Exit code 0\.\n/, "")
        ).trimEnd(),
      }
    case "write_file":
      return { code: String(args.content ?? ""), output: "" }
    default:
      return null
  }
}

// Largest first, in seconds. A month is a twelfth of 365 days, so 364 days is 11 months ago, not 12.
const AGO: [Intl.RelativeTimeFormatUnit, number][] = [
  ["year", 365 * 86400],
  ["month", (365 / 12) * 86400],
  ["week", 7 * 86400],
  ["day", 86400],
  ["hour", 3600],
  ["minute", 60],
]

// Intl formatters are slow to create and used every render, so each is made once per language.
const made = new Map<string, unknown>()
function formatter<T>(kind: string, make: (language: string) => T): T {
  const key = `${kind} ${locale()}`
  if (!made.has(key)) made.set(key, make(locale()))
  return made.get(key) as T
}

/** In the largest whole unit: just now, 5 minutes ago, yesterday. */
export function timeAgo(seconds: number, now = Date.now() / 1000): string {
  const elapsed = now - seconds
  const unit = AGO.find(([, length]) => elapsed >= length)
  if (!unit) return t().dates.justNow
  return formatter(
    "ago",
    (language) => new Intl.RelativeTimeFormat(language, { numeric: "auto" })
  ).format(-Math.floor(elapsed / unit[1]), unit[0])
}

/** Night until 5, then morning, afternoon from 12, evening from 18. */
export function greeting(now = new Date()): string {
  const hour = now.getHours()
  const greetings = t().home.greeting
  if (hour < 5) return greetings.night
  if (hour < 12) return greetings.morning
  if (hour < 18) return greetings.afternoon
  return greetings.evening
}

export const formatDateTime = (seconds: number) =>
  formatter(
    "date and time",
    (language) =>
      new Intl.DateTimeFormat(language, {
        dateStyle: "medium",
        timeStyle: "short",
      })
  ).format(seconds * 1000)

export const formatNumber = (count: number) =>
  formatter("number", (language) => new Intl.NumberFormat(language)).format(
    count
  )

export function formatDuration(seconds: number, messages = t()): string {
  const total = Math.max(0, Math.round(seconds))
  const minutes = Math.floor(total / 60)
  if (minutes >= 60)
    return messages.durationHours(Math.floor(minutes / 60), minutes % 60)
  return messages.duration(minutes, total % 60)
}

/** A model the runtime doesn't offer shows its id, without the provider. */
export const modelName = (spec: string, models: Status["models"] = []) =>
  models.find(({ id }) => id === spec)?.name ?? spec.split(":").pop() ?? spec

/** An agent the runtime adds shows its own name. */
export function agentName(agent: string): string {
  const say = t().settings
  const names: Record<string, string> = {
    main: say.mainAgent,
    computer: say.computerAgent,
    coding: say.codingAgent,
  }
  return names[agent] ?? agent
}

/** An effort the interface doesn't name shows its id. */
export const effortName = (effort: string) =>
  (t().settings.efforts as Record<string, string | undefined>)[effort] ?? effort

/** To the cent, or a hundredth of a cent under a dollar. What would round to zero shows as under that, not zero. */
export function formatDollars(dollars: number): string {
  if (dollars > 0 && dollars < 0.00005) return `<${formatDollars(0.0001)}`
  const digits = dollars < 1 ? 4 : 2
  return formatter(
    `dollars ${digits}`,
    (language) =>
      new Intl.NumberFormat(language, {
        style: "currency",
        currency: "USD",
        currencyDisplay: "narrowSymbol",
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      })
  ).format(dollars)
}

export const formatCost = (cost: Cost) =>
  formatDollars(
    cost.input +
      cost.cached +
      cost.cache_write +
      cost.output +
      (cost.search ?? 0)
  )

export type Connection = { connected: boolean; label: string }

export function connectionOf({
  computer,
}: Pick<DesktopStatus, "computer">): Connection {
  const say = t().connection
  return {
    connected: computer.connected,
    label: computer.connected ? say.connected : say.disconnected,
  }
}

/** E-SERVICE when the API can't be reached, E-DESKTOP when the desktop can't, or a run's ErrorCode and id. */
export type Problem = {
  code: "E-SERVICE" | ErrorCode
  detail: string
  run?: string
}

export function problemOf(
  desktop: Pick<DesktopStatus, "computer"> | null,
  offline: boolean
): Problem | null {
  if (offline) return { code: "E-SERVICE", detail: "" }
  if (!desktop || desktop.computer.connected) return null
  return { code: "E-DESKTOP", detail: desktop.computer.detail }
}

/** Always in English, whatever the interface's language, for whoever fixes it. */
export function problemReport(problem: Problem, since: Date): string {
  return [
    `Error: ${problem.code}`,
    problem.detail && `Detail: ${problem.detail}`,
    problem.run && `Run: ${problem.run}`,
    `Since: ${since.toISOString()}`,
    `Copied: ${new Date().toISOString()}`,
    `Page: ${location.href}`,
    `Browser: ${navigator.userAgent}`,
  ]
    .filter(Boolean)
    .join("\n")
}

/** A search query as read: `site:` filters move after the words, by host ("hours | example.org"). */
export function searchedFor(query: string): string {
  const sites: string[] = []
  const words = query.replace(/\bsite:(\S+)/giu, (filter, site: string) => {
    const host = hostOf(`https://${site}`)
    if (host === null) return filter
    if (!sites.includes(host)) sites.push(host)
    return ""
  })
  if (sites.length === 0) return query
  const rest = words
    .replace(/\bOR\b/gu, " ")
    .replace(/\s+/gu, " ")
    .trim()
  return rest ? `${rest} | ${sites.join(" · ")}` : query
}

/** A link's host without "www.", or null if it is no web address. */
export function hostOf(url: string): string | null {
  try {
    const { protocol, hostname } = new URL(url)
    return /^https?:$/u.test(protocol) && hostname
      ? hostname.replace(/^www\./u, "")
      : null
  } catch {
    return null
  }
}

/** The site of a cited source: a link whose words are exactly its address's site ("example.org" for
 * https://www.example.org/a), else null. Not a path, a port or an address the page linked by itself
 * ("www.example.org"). */
export function citedSite(words: string, url: string): string | null {
  const host = hostOf(url)
  return host &&
    /^[\p{L}\p{N}.-]+$/u.test(words) &&
    !/^www\./iu.test(words) &&
    hostOf(`https://${words}`) === host
    ? host
    : null
}
