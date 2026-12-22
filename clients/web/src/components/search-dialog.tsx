import {
  useEffect,
  useRef,
  useState,
  type ComponentProps,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
} from "react"

import { ChatIcon, ComposeIcon, FolderPlusIcon } from "@/components/icons"
import { PAGES } from "@/components/settings/settings-dialog"
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog"
import { SidebarMenuSkeleton } from "@/components/ui/sidebar"
import { useNow } from "@/hooks/use-now"
import { useSearch } from "@/hooks/use-search"
import type { Conversation, SearchHit } from "@/lib/api"
import { nameOf } from "@/lib/conversations"
import { timeAgo } from "@/lib/format"
import { everyLanguage, useT } from "@/lib/i18n"
import { isComposing, shortcutLabel, type Shortcut } from "@/lib/keys"
import { openSettings } from "@/lib/settings"
import { openRun, runHref } from "@/lib/route"
import { marked } from "@/lib/search"
import type { Messages } from "@/locales/zh-Hant"
import { cn } from "cn"

// Without a query, recent conversations show this many at a time. With one, the runtime returns pages of this size.
const PAGE = 10

/** A command the search offers above the conversations, with its shortcut if it has one. */
type Action = {
  id: string
  icon: ReactNode
  label: (messages: Messages) => string // per language; a query matches any of them
  shortcut?: Shortcut
  href?: string
  run: () => void
}
/** A command, or a conversation with the snippet around the match, if any. */
type Item = Action | SearchHit

type SearchProps = {
  conversations: Conversation[]
  names: Record<string, string> // by project id
  newShortcut: Shortcut
  onNew: () => void
  onNewProject: () => void
  onOpen: () => void // a conversation was opened
}

/** ⌘K search for actions, settings and conversations. Commands match any supported language. */
export function SearchDialog({
  open,
  onOpenChange,
  finalFocus,
  ...props
}: SearchProps & {
  open: boolean
  onOpenChange: (open: boolean) => void
  finalFocus?: ComponentProps<typeof DialogContent>["finalFocus"]
}) {
  const t = useT()
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {/* One fixed height whatever it finds, so it doesn't jump as the list changes. Full screen on a phone. */}
      <DialogContent
        finalFocus={finalFocus}
        className="flex h-[min(30rem,calc(100dvh-2rem))] flex-col gap-0 overflow-hidden p-0 max-sm:h-dvh max-sm:max-w-full max-sm:rounded-none sm:max-w-2xl"
      >
        <DialogTitle className="sr-only">{t.chats.search}</DialogTitle>
        <SearchBody {...props} onClose={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  )
}

/** Mounted on each opening, so it opens empty. Choosing a row closes the dialog, then runs the row's action. */
function SearchBody({
  conversations,
  names,
  newShortcut,
  onNew,
  onNewProject,
  onOpen,
  onClose,
}: SearchProps & { onClose: () => void }) {
  const t = useT()
  const [query, setQuery] = useState("")
  const [active, setActive] = useState(0)
  const list = useRef<HTMLDivElement>(null)
  const now = useNow(true, 60_000)
  const { hits, more, reading, added } = useSearch(query, conversations)
  const [recent, setRecent] = useState(PAGE) // how many of the recents are listed
  const words = query.trim().toLocaleLowerCase()
  const searching = words !== ""
  const matchesLabel = (label: (messages: Messages) => string) =>
    everyLanguage(label).some((name) =>
      name.toLocaleLowerCase().includes(words)
    )
  const actions = (
    [
      {
        id: "new",
        icon: <ComposeIcon />,
        label: (m) => m.sidebar.new,
        shortcut: newShortcut,
        href: runHref(null),
        run: onNew,
      },
      {
        id: "new-project",
        icon: <FolderPlusIcon />,
        label: (m) => m.sidebar.newProject,
        run: onNewProject,
      },
    ] satisfies Action[]
  ).filter((action) => matchesLabel(action.label))
  // A match on "Settings" shows every settings page. Otherwise, match individual page names.
  const matchesSettings = matchesLabel((m) => m.settings.title)
  const settings: Action[] = searching
    ? PAGES.map(({ id, icon: Icon }) => ({
        id,
        icon: <Icon className="size-4 shrink-0" />,
        label: (m: Messages) => m.settings[id],
        run: () => openSettings(id),
      })).filter((page) => matchesSettings || matchesLabel(page.label))
    : []
  const found: SearchHit[] = searching
    ? (hits ?? [])
    : conversations
        .slice(0, recent)
        .map((conversation) => ({ conversation, snippet: null }))
  // The list continues as its end nears: the search's next page, or more of the already loaded recents.
  const next = searching
    ? more
    : recent < conversations.length
      ? () => setRecent((count) => count + PAGE)
      : null
  // Observed again when a new page's end replaces the last one, and as the recents grow under the same end.
  const [end, setEnd] = useState<HTMLDivElement | null>(null)
  const goOn = useRef(next)
  useEffect(() => {
    goOn.current = next
  })
  const ends = next !== null
  useEffect(() => {
    if (!end || !ends) return
    const observer = new IntersectionObserver(
      ([entry]) => entry.isIntersecting && goOn.current?.(),
      { root: list.current }
    )
    observer.observe(end)
    return () => observer.disconnect()
  }, [end, ends, recent])
  // Use one row index across sections for keyboard navigation.
  const sections: { label: string; items: Item[]; first: number }[] = []
  let start = 0
  for (const [label, items] of [
    [t.chats.actions, actions],
    [t.settings.title, settings],
    [t.chats.chats, found],
  ] as const) {
    if (items.length === 0) continue
    sections.push({ label, items, first: start })
    start += items.length
  }
  const shown = sections.flatMap((section) => section.items)
  const current = Math.min(active, shown.length - 1)

  useEffect(() => {
    list.current
      ?.querySelector(`[data-index="${current}"]`)
      ?.scrollIntoView({ block: "nearest" })
  }, [current])

  const choose = (item: Item) => {
    onClose()
    if ("run" in item) return item.run()
    openRun(item.conversation.id)
    onOpen()
  }
  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (isComposing(event.nativeEvent)) return
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault()
      const step = event.key === "ArrowDown" ? 1 : -1
      setActive(Math.max(0, Math.min(shown.length - 1, current + step)))
    } else if (event.key === "Enter" && shown[current]) {
      event.preventDefault()
      choose(shown[current])
    }
  }

  return (
    <>
      {/* 16px on a phone, which zooms in on smaller text. */}
      <input
        autoFocus
        value={query}
        placeholder={t.chats.search}
        aria-label={t.chats.search}
        role="combobox"
        aria-expanded
        aria-controls="search-results"
        aria-activedescendant={
          shown[current] ? `search-result-${current}` : undefined
        }
        onChange={(event) => {
          setQuery(event.target.value)
          setActive(0)
          // Back to the top. Scrolled down, a new query's first page would have its end in view and load the next.
          list.current?.scrollTo({ top: 0 })
        }}
        onKeyDown={onKeyDown}
        // h-13 puts its center level with the close button's, 26px down. Its text is on the 16px column, as the rows'.
        className="h-13 shrink-0 border-b bg-transparent pr-14 pl-4 text-base outline-none placeholder:text-muted-foreground md:text-sm"
      />
      {/* scroll-py matches p, so rows scrolled to keep their margin. Inset 8px, a row (radius 12) is concentric with
          the dialog (20) and its text sits on the 16px column. On a phone results sit on the page's background. */}
      <div
        ref={list}
        id="search-results"
        role="listbox"
        aria-label={t.chats.search}
        className="min-h-0 flex-1 scroll-py-2 overflow-y-auto p-2 max-sm:bg-background"
      >
        {searching && hits !== null && shown.length === 0 && (
          <p className="mt-8 text-center text-sm text-muted-foreground">
            {t.chats.none}
          </p>
        )}
        {sections.map(({ label, items, first }) => (
          <Section key={label} label={label}>
            {items.map((item, at) => {
              const row = {
                index: first + at,
                // Rows a new page brought animate in as the sidebar's do.
                arriving: items === found && at >= items.length - added,
                current,
                onHover: setActive,
                onChoose: () => choose(item),
              }
              if ("run" in item)
                return (
                  <ActionRow
                    key={item.id}
                    action={item}
                    query={query}
                    {...row}
                  />
                )
              const project = item.conversation.project
              return (
                <Row
                  key={item.conversation.id}
                  href={runHref(item.conversation.id)}
                  {...row}
                >
                  <span className="flex items-center gap-2.5 text-sm">
                    <ChatIcon className="shrink-0" />
                    <span className="min-w-0 flex-1 truncate">
                      <Marked text={nameOf(item.conversation)} query={query} />
                    </span>
                    {project && names[project] && (
                      <span className="max-w-[40%] shrink-0 truncate text-xs text-muted-foreground">
                        {names[project]}
                      </span>
                    )}
                    {/* As wide as the language's longest (20 小時前, 20 minutes ago), so project names line up. */}
                    <span className="min-w-14 shrink-0 text-right text-xs text-muted-foreground [&:lang(en)]:min-w-22">
                      {timeAgo(item.conversation.last, now)}
                    </span>
                  </span>
                  {/* Under the name, indented past the icon. */}
                  {item.snippet && (
                    <span className="mt-0.5 block truncate pl-7.5 text-sm text-muted-foreground">
                      <Marked text={item.snippet} query={query} />
                    </span>
                  )}
                </Row>
              )
            })}
          </Section>
        ))}
        {/* Placeholder rows for conversations, under the locally matched commands and settings. Shown only for a slow
            response, timed from the last key press (keyed by query), since a quick one would flash. */}
        {searching && hits === null && (
          <Section
            key={query}
            label={t.chats.chats}
            className="animate-in delay-300 duration-200 ease-(--ease-out) fill-mode-both fade-in motion-reduce:animate-none"
          >
            <LoadingRows />
          </Section>
        )}
        {reading ? <LoadingRows ref={setEnd} /> : next && <div ref={setEnd} />}
      </div>
    </>
  )
}

/** Placeholder rows: three row shapes pulsing together, like the sidebar's next page. */
function LoadingRows({ ref }: { ref?: Ref<HTMLDivElement> }) {
  const t = useT()
  return (
    <div ref={ref} role="status" className="motion-safe:animate-pulse">
      <span className="sr-only">{t.common.loading}</span>
      {Array.from({ length: 3 }, (_, index) => (
        <SidebarMenuSkeleton key={index} showIcon className="h-9" />
      ))}
    </div>
  )
}

function Section({
  label,
  className,
  children,
}: {
  label: string
  className?: string
  children: ReactNode
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={cn("not-first:mt-2", className)}
    >
      <div className="px-2 pt-2 pb-1 text-xs text-muted-foreground">
        {label}
      </div>
      {children}
    </div>
  )
}

function ActionRow({
  action,
  query,
  ...row
}: {
  action: Action
  index: number
  arriving: boolean
  current: number
  query: string
  onHover: (index: number) => void
  onChoose: () => void
}) {
  const t = useT()
  return (
    <Row href={action.href} {...row}>
      <span className="flex items-center gap-2.5 text-sm">
        {action.icon}
        <span className="min-w-0 flex-1 truncate">
          <Marked text={action.label(t)} query={query} />
        </span>
        {/* Hidden on touch screens, which have no keyboard. Plain text like the times, ending on their column. */}
        {action.shortcut && (
          <kbd className="shrink-0 font-sans text-xs text-muted-foreground pointer-coarse:hidden">
            {shortcutLabel(action.shortcut)}
          </kbd>
        )}
      </span>
    </Row>
  )
}

/** One choice in the list, highlighted while the arrow keys or the pointer are on it. */
function Row({
  index,
  arriving,
  current,
  href,
  onHover,
  onChoose,
  children,
}: {
  index: number
  arriving: boolean // it came with a next page
  current: number
  href?: string
  onHover: (index: number) => void
  onChoose: () => void
  children: ReactNode
}) {
  return (
    <a
      id={`search-result-${index}`}
      data-index={index}
      role="option"
      aria-selected={index === current}
      href={href}
      tabIndex={-1}
      onMouseMove={() => onHover(index)}
      onClick={(event) => {
        event.preventDefault()
        onChoose()
      }}
      className={cn(
        "block cursor-pointer rounded-lg px-2 py-2 outline-none",
        arriving && "arrive-row",
        index === current && "bg-muted"
      )}
    >
      {children}
    </a>
  )
}

/** Highlights matches and dims the rest. Text without a match (a setting found in another language) stays as is. */
export function Marked({ text, query }: { text: string; query: string }) {
  const pieces = marked(text, query)
  if (!pieces.some((piece) => piece.match)) return text
  return pieces.map((piece, n) =>
    piece.match ? (
      <mark key={n} className="bg-transparent text-foreground">
        {piece.text}
      </mark>
    ) : (
      <span key={n} className="text-muted-foreground/70">
        {piece.text}
      </span>
    )
  )
}
