import { useId, useState } from "react"
import { cn } from "cn"

import {
  EllipsisIcon,
  PencilIcon,
  PlugIcon,
  RetryIcon,
  TrashIcon,
} from "@/components/icons"
import {
  OsLogo,
  Problem,
  StateLabel,
  type State,
} from "@/components/settings/computers/parts"
import { Button } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import type { DesktopStatus, SavedComputer } from "@/lib/api"
import { failureLine, wordOf } from "@/lib/computers"
import { useT } from "@/lib/i18n"

/** Why a connect request failed: in the page's words when the runtime gave a known reason, and its own text. */
export type Failure = { why: string | null; text: string }

/** A saved computer: its OS, name, address, state, and why it fails when it does (session, connect request or Windows
 * Tools host). One not connected shows 連線 directly; a failed one shows why in its label's tooltip, and its retry is
 * first in its menu with the other actions. A computer made here is shut down rather than disconnected, and only
 * renamed. */
export function ComputerRow({
  computer,
  live,
  connecting,
  error,
  onConnect,
  onDisconnect,
  onEdit,
  onDelete,
}: {
  computer: SavedComputer
  live: DesktopStatus | undefined // as the status lists it, while it is connected
  connecting: boolean // connecting from this page, until the status shows it
  error: Failure | undefined // why its last connect request failed
  onConnect: () => void
  onDisconnect: () => void
  onEdit: () => void
  onDelete: () => void
}) {
  const t = useT()
  const words = t.settings.computer
  const state: State | null = connecting
    ? "connecting"
    : !live
      ? error
        ? "failed"
        : null
      : live.computer.connected
        ? "connected"
        : live.computer.final
          ? "failed"
          : "connecting"
  const local = computer.kind === "local"
  const connected =
    state === "connected" || (state === "connecting" && !connecting)
  // Why it can't connect here now, in place of 連線.
  const refused =
    !live &&
    !connecting &&
    !!computer.reason &&
    (wordOf(words, computer.reason) ?? words.failed)
  // Show its state while connected or connecting. Otherwise show 連線, with the state fading out as it was.
  const on = state === "connected" || state === "connecting"
  const [shown, setShown] = useState<"connected" | "connecting">("connecting")
  if (on && state !== shown) setShown(state)
  const tools = live?.windows_tools
  // Why it failed: the session's own reason and text, else its connect request's; never nothing.
  const failure: Failure = live
    ? {
        why: wordOf(words, live.computer.reason),
        text: live.computer.detail,
      }
    : (error ?? { why: null, text: "" })
  const [why, setWhy] = useState(false) // the failure's tooltip, open
  const described = useId()

  return (
    <div className="py-2.5">
      <div className="flex min-h-9 items-center gap-2.5">
        <OsLogo os={computer.os} className="size-4" />
        <div className="min-w-0 flex-1">
          <div className="truncate">{computer.name}</div>
          <div className="mt-0.5 truncate text-xs text-muted-foreground">
            {local ? words.systems.linux : computer.address}
          </div>
        </div>
        {state === "failed" ? (
          // Why, on hover, focus or a tap.
          <Tooltip open={why} onOpenChange={setWhy}>
            <TooltipTrigger
              closeOnClick={false}
              render={
                <button
                  type="button"
                  aria-describedby={described}
                  onClick={() => setWhy(true)}
                  className="-my-1 shrink-0 rounded-md py-1 outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
                />
              }
            >
              <StateLabel state="failed" />
            </TooltipTrigger>
            <TooltipContent side="top" align="end" className="break-words">
              {failureLine(words, failure)}
            </TooltipContent>
            <span id={described} className="sr-only">
              {failureLine(words, failure)}
            </span>
          </Tooltip>
        ) : (
          <>
            {refused ? (
              <span className="shrink-0 text-muted-foreground">{refused}</span>
            ) : (
              // 連線 and its state cross-fade in one grid cell as wide as the wider, so nothing beside them moves.
              <div className="grid shrink-0 items-center justify-items-end *:[grid-area:1/1]">
                <span
                  inert={!on}
                  className={cn(
                    SWAP,
                    "flex",
                    on ? "opacity-100" : "scale-95 opacity-0"
                  )}
                >
                  <StateLabel state={shown} />
                </span>
                <Button
                  variant="outline"
                  size="xs"
                  inert={on}
                  onClick={onConnect}
                  className={cn(SWAP, on && "scale-95 opacity-0")}
                >
                  {words.connect}
                </Button>
              </div>
            )}
          </>
        )}
        {/* The icon ends where the rows' text ends. */}
        <DropdownMenu>
          <DropdownMenuTrigger
            render={
              <Button
                variant="ghost"
                size="icon-xs"
                aria-label={words.more(computer.name)}
                className="-mr-1.5 text-muted-foreground"
              />
            }
          >
            <EllipsisIcon className="size-4" />
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {state === "failed" && (
              <DropdownMenuItem onClick={onConnect}>
                <RetryIcon />
                {words.connect}
              </DropdownMenuItem>
            )}
            {connected && (
              <DropdownMenuItem onClick={onDisconnect}>
                <PlugIcon />
                {local ? words.shutDown : words.disconnect}
              </DropdownMenuItem>
            )}
            <DropdownMenuItem onClick={onEdit}>
              <PencilIcon />
              {local ? words.rename : t.settings.editMemory}
            </DropdownMenuItem>
            <DropdownMenuItem
              variant="destructive"
              disabled={connecting}
              onClick={onDelete}
            >
              <TrashIcon />
              {t.settings.deleteMemory}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
      {tools && !tools.connected && state !== "failed" && (
        <Problem text={tools.detail} />
      )}
    </div>
  )
}

const SWAP =
  "transition-[opacity,scale] duration-200 ease-(--ease-out) motion-reduce:transition-none"
