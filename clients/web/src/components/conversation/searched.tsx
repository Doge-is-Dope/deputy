import { useState, type CSSProperties } from "react"

import { Favicon } from "@/components/favicon"
import { GlobeIcon, SearchIcon } from "@/components/icons"
import {
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceLine,
  TraceTitle,
} from "@/components/ui/trace"
import { hostOf, searchedFor } from "@/lib/format"
import { useT } from "@/lib/i18n"

// As Codex: up to three site icons, each tucked under the one before.
const SHOWN_SITES = 3
// Sources listed before "+N more".
const SHOWN_SOURCES = 5

/** "Searched the web" after the icons of the sites it found, which pop in one after another. Open: the queries, then
 * the pages found, as the answer may not rest on them. */
export function Searched({
  queries,
  sources,
  searching = false,
  open,
  onOpen,
  gone = false,
}: {
  queries: string[]
  sources: { url: string; title: string }[]
  searching?: boolean // under way: a turning globe until sites are found, and the title shimmers
  // Kept by the thread, as the row moves under the worked line when the work folds.
  open: boolean
  onOpen: (open: boolean) => void
  gone?: boolean // folds away, its sources cited in the reply
}) {
  const t = useT()
  const sites = [...new Set(sources.flatMap(({ url }) => hostOf(url) ?? []))]
  const [all, setAll] = useState(false)
  const shown = all ? sources : sources.slice(0, SHOWN_SOURCES)
  return (
    <div
      inert={gone}
      data-gone={gone || undefined}
      // Folding away, it shuts by the height transition every arriving row has (index.css arrive-line). The margin
      // leaves room for a focus ring, since it clips.
      className="-mx-1 arrive-line overflow-hidden px-1 data-gone:mb-0 data-gone:h-0 data-gone:opacity-0"
    >
      <TraceCollapsible open={open} onOpenChange={onOpen}>
        <TraceCollapsibleTrigger>
          <TraceLine className="min-h-7">
            <span aria-hidden className="flex shrink-0 items-center">
              {sites.length === 0 ? (
                <GlobeIcon turning={searching} className="size-4" />
              ) : (
                sites.slice(0, SHOWN_SITES).map((site, index) => (
                  <span
                    key={site}
                    className="-ms-1.5 pop-in flex size-4.5 items-center justify-center rounded-full bg-background ring-2 ring-background first:ms-0"
                    style={
                      {
                        zIndex: SHOWN_SITES - index,
                        "--pop-index": index,
                      } as CSSProperties
                    }
                  >
                    <Favicon host={site} className="size-4 rounded-full" />
                  </span>
                ))
              )}
            </span>
            <TraceTitle className={searching ? "shimmer" : undefined}>
              {searching ? t.run.searching : t.notes.searched}
            </TraceTitle>
          </TraceLine>
        </TraceCollapsibleTrigger>
        <TraceCollapsibleContent>
          <div className="space-y-3">
            {queries.length > 0 && (
              <p className="flex gap-2 text-sm leading-6 text-muted-foreground">
                <SearchIcon className="mt-1 size-4 shrink-0" />
                <span>{queries.map(searchedFor).join(" · ")}</span>
              </p>
            )}
            {sources.length > 0 && (
              <ul className="flex flex-wrap gap-2">
                {shown.map(({ url, title }) => {
                  const host = hostOf(url) ?? url
                  return (
                    <li key={url} className="max-w-72 min-w-0">
                      <a
                        href={url}
                        target="_blank"
                        rel="noopener noreferrer"
                        title={url}
                        className="flex h-8 items-center gap-2 rounded-full bg-muted px-3 text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
                      >
                        <Favicon host={host} className="size-4 rounded-sm" />
                        <span className="truncate">{title || host}</span>
                      </a>
                    </li>
                  )
                })}
                {!all && sources.length > SHOWN_SOURCES && (
                  <li>
                    <button
                      type="button"
                      onClick={() => setAll(true)}
                      className="flex h-8 items-center rounded-full bg-muted px-3 text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
                    >
                      {t.notes.moreSources(sources.length - SHOWN_SOURCES)}
                    </button>
                  </li>
                )}
              </ul>
            )}
          </div>
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </div>
  )
}
