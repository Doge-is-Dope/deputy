import { type ComponentType, type SVGProps } from "react"
import { cn } from "cn"

import { ComputerIcon } from "@/components/computer-icon"

/** A row in the menu above the composer: a computer to mention, or adding files. */
export type MenuRow = {
  key: string
  label: string
  icon?: ComponentType<SVGProps<SVGSVGElement>> // for rows that aren't computers
  computer?: string // a computer's id, which picks its icon
  off?: boolean // couldn't connect: greyed out, not selectable
  apart?: boolean // a divider above it
}

/** Opened by plus or a typed @. The textarea handles its keys (composer.tsx) and marks the `active` row as its active
 * descendant. */
export function AttachMenu({
  id,
  label,
  rows,
  active,
  onPoint,
  onChoose,
}: {
  id: string
  label: string
  rows: MenuRow[]
  active: string | undefined
  onPoint: (key: string) => void
  onChoose: (row: MenuRow) => void
}) {
  return (
    <div
      id={id}
      role="listbox"
      aria-label={label}
      // Clicking keeps focus in the textarea, where the menu's keys work.
      onMouseDown={(event) => event.preventDefault()}
      className="absolute bottom-full -left-px mb-2 w-max max-w-80 min-w-36 rounded-popup bg-popover p-popup text-sm text-popover-foreground shadow-md ring-1 ring-foreground/10 transition-[opacity,translate] duration-150 ease-(--ease-out) motion-reduce:transition-none starting:translate-y-1 starting:opacity-0"
    >
      {rows.map((row) => {
        const { key, label, icon: Icon, computer, off, apart } = row
        return (
          <div key={key}>
            {apart && <div aria-hidden className="mx-2 my-1 h-px bg-border" />}
            <div
              id={menuRowId(id, key)}
              role="option"
              aria-selected={key === active}
              aria-disabled={off || undefined}
              onMouseMove={() => !off && key !== active && onPoint(key)}
              onClick={off ? undefined : () => onChoose(row)}
              className={cn(
                "flex cursor-default items-center gap-2 rounded-row px-2 py-1.5",
                key === active && "bg-accent text-accent-foreground",
                off && "opacity-50"
              )}
            >
              {computer ? (
                <ComputerIcon id={computer} />
              ) : (
                Icon && (
                  <Icon className="size-4 shrink-0 text-muted-foreground" />
                )
              )}
              <span className="truncate">{label}</span>
            </div>
          </div>
        )
      })}
    </div>
  )
}

/** Used as the textarea's aria-activedescendant. */
export const menuRowId = (list: string, key: string) => `${list}-${key}`
