import { useRef, useState, type ComponentType, type SVGProps } from "react"
import { cn } from "cn"

import {
  GearIcon,
  MemoryIcon,
  MonitorIcon,
  PersonIcon,
  ShieldCheckIcon,
  SparkleIcon,
} from "@/components/icons"
import { Dialog, DialogContent, DialogTitle } from "@/components/ui/dialog"
import { type Status } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { closeSettings, useOpenedSettings } from "@/lib/settings"
import { General } from "@/components/settings/general"
import { Computers } from "@/components/settings/computers/page"
import { PageTitle } from "@/components/settings/layout"
import { Model } from "@/components/settings/model"
import { Permissions } from "@/components/settings/permissions"
import { Account } from "@/components/settings/account"
import { MemoryPage } from "@/components/settings/memory"

type SettingsPage =
  "general" | "model" | "permissions" | "memory" | "computers" | "account"

// Each page's icon and content, named in the interface's language. The search also finds pages by name.
export const PAGES: {
  id: SettingsPage
  icon: ComponentType<SVGProps<SVGSVGElement>>
  Content: ComponentType<{
    status: Status | null
    offline: boolean
    onClose: () => void // a page's link elsewhere closes the settings to go there
  }>
  titled?: true // the page shows its own title (PageTitle), with an action at its right
}[] = [
  { id: "general", icon: GearIcon, Content: General },
  { id: "model", icon: SparkleIcon, Content: Model },
  { id: "permissions", icon: ShieldCheckIcon, Content: Permissions },
  { id: "memory", icon: MemoryIcon, Content: MemoryPage },
  { id: "computers", icon: MonitorIcon, Content: Computers, titled: true },
  { id: "account", icon: PersonIcon, Content: Account },
]

/** Browser settings, plus the computers the agent works on. Opened from the sidebar, or at a page (openSettings). */
export function SettingsDialog({
  status,
  offline,
}: {
  status: Status | null
  offline: boolean
}) {
  const t = useT()
  const [page, setPage] = useState<SettingsPage>("general")
  // Opened at a given page from elsewhere, as a memory line in the conversation opens it at that memory.
  const asked = useOpenedSettings()
  const [seen, setSeen] = useState(asked)
  if (asked !== seen) {
    setSeen(asked)
    const at = PAGES.find(({ id }) => id === asked.page)
    if (asked.open && at) setPage(at.id)
  }
  const { Content, titled } = PAGES.find(({ id }) => id === page)!
  // Focus the dialog itself, so no page shows a focus ring until the user moves to one.
  const popup = useRef<HTMLDivElement>(null)

  return (
    <Dialog open={asked.open} onOpenChange={(next) => !next && closeSettings()}>
      {/* Full screen on a phone, like the search. */}
      <DialogContent
        ref={popup}
        initialFocus={popup}
        className="flex h-[min(40rem,calc(100dvh-2rem))] flex-col gap-0 overflow-hidden p-0 max-sm:h-dvh max-sm:max-w-full max-sm:rounded-none sm:max-w-4xl md:flex-row"
      >
        {/* pt-2.5 puts the title's center level with the close button's, 26px down. The title starts where the icons'
            boxes do, at the pages' own padding (pl-row-icon, or px-2.25 on a phone). */}
        <aside className="flex shrink-0 flex-col gap-3 border-b p-3 pt-2.5 md:w-52 md:gap-2 md:border-r md:border-b-0 md:bg-sidebar">
          <DialogTitle className="flex h-8 items-center pr-2.5 pl-row-icon max-md:pl-2.25">
            {t.settings.title}
          </DialogTitle>
          {/* On a narrow screen the pages scroll sideways with no scrollbar track (Windows keeps one). py-1 leaves
              room for the focus ring, and onFocus brings a half-hidden page in whole. The row fades at its end; the
              space after the last page keeps it clear of the fade. */}
          <nav
            aria-label={t.settings.pages}
            className="-mx-3 -my-1 flex scroll-px-3 [scrollbar-width:none] overflow-x-auto py-1 pr-11 pl-3 max-md:[mask-image:linear-gradient(to_right,black_calc(100%-2.75rem),transparent)] md:m-0 md:flex-col md:gap-0.5 md:overflow-visible md:p-0"
          >
            {PAGES.map(({ id, icon: Icon }) => (
              <button
                key={id}
                type="button"
                aria-current={id === page ? "page" : undefined}
                onClick={() => setPage(id)}
                onFocus={(event) =>
                  event.currentTarget.scrollIntoView({
                    block: "nearest",
                    inline: "nearest",
                  })
                }
                className={cn(
                  "flex h-8 shrink-0 items-center gap-2 rounded-md pr-2.5 pl-row-icon outline-none hover:bg-sidebar-accent focus-visible:ring-2 focus-visible:ring-sidebar-ring max-md:px-2.25 md:gap-2.5",
                  id === page && "bg-sidebar-accent"
                )}
              >
                <Icon className="size-4 shrink-0 md:size-5" />
                {t.settings[id]}
              </button>
            ))}
          </nav>
        </aside>

        <main className="min-h-0 flex-1 overflow-y-auto bg-background px-5 pt-6 pb-10 md:px-8 md:pt-12">
          {!titled && <PageTitle>{t.settings[page]}</PageTitle>}
          <Content status={status} offline={offline} onClose={closeSettings} />
        </main>
      </DialogContent>
    </Dialog>
  )
}
