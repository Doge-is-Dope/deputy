import type { ReactNode } from "react"
import { cn } from "cn"

import { LinuxLogoIcon, WindowsLogoIcon } from "@/components/icons"
import { Dialog, DialogContent } from "@/components/ui/dialog"
import { Sheet, SheetContent } from "@/components/ui/sheet"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useCopy } from "@/hooks/use-copy"
import { useIsMobile } from "@/hooks/use-mobile"
import type { SavedComputer } from "@/lib/api"
import { useT } from "@/lib/i18n"

export type State = "connected" | "connecting" | "failed"

/** A computer's OS, as its coloured logo. */
export function OsLogo({
  os,
  className,
}: {
  os: SavedComputer["os"]
  className?: string
}) {
  const Logo = os === "windows" ? WindowsLogoIcon : LinuxLogoIcon
  return <Logo className={cn("shrink-0", className)} />
}

/** Connected, connecting or unreachable, as a dot and a word. The dot's color eases between states. */
export function StateLabel({ state }: { state: State }) {
  const t = useT()
  const label = {
    connected: t.settings.connected,
    connecting: t.settings.connecting,
    failed: t.settings.computer.failed,
  }[state]
  return (
    <span className="inline-flex shrink-0 items-center gap-2 whitespace-nowrap text-muted-foreground">
      <span
        aria-hidden
        className={cn(
          "size-2 shrink-0 rounded-full transition-colors duration-200 ease-(--ease-out) motion-reduce:transition-none",
          state === "connected"
            ? "bg-success"
            : state === "failed"
              ? "bg-destructive"
              : "bg-muted-foreground"
        )}
      />
      {label}
    </span>
  )
}

/** A connection's failure: why, in the page's words if known, then the raw text. A click on the raw text copies it,
 * and the tooltip stays open to say so. */
export function Problem({ why, text }: { why?: string; text: string }) {
  const t = useT()
  const { copied, copy } = useCopy()
  return (
    <div className="ml-6.5 pb-1">
      {why && <p className="mt-1 text-xs leading-5">{why}</p>}
      {text && (
        <Tooltip>
          <TooltipTrigger
            closeOnClick={false}
            render={
              <button
                type="button"
                className="mt-1 block max-w-full rounded-sm text-left font-mono text-xs leading-5 break-words text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
                onClick={() => copy(text)}
              />
            }
          >
            {text}
          </TooltipTrigger>
          <TooltipContent side="bottom">
            {copied ? t.common.copied : t.common.copy}
          </TooltipContent>
        </Tooltip>
      )}
    </div>
  )
}

/** The add and edit dialogs: centred on a wide screen, from the bottom on a phone. */
export function Surface({
  open,
  onOpenChange,
  children,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  children: ReactNode
}) {
  const phone = useIsMobile()
  return phone ? (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent side="bottom" className="gap-3 px-4 pt-4">
        {children}
      </SheetContent>
    </Sheet>
  ) : (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent showCloseButton={false} className="sm:max-w-md">
        {children}
      </DialogContent>
    </Dialog>
  )
}

/** Text with any CU_… setting name set as code. */
export function WithSettingNames({ text }: { text: string }) {
  return text.split(/(\bCU_[A-Z_]+\b)/).map((part, index) =>
    index % 2 ? (
      <code key={index} className="font-mono">
        {part}
      </code>
    ) : (
      part
    )
  )
}
