import { useRef, useState, type ComponentProps } from "react"

import { isComposing } from "@/lib/keys"
import { Input } from "@/components/ui/input"
import { ActionDialog } from "@/components/ui/dialog"
import { useT } from "@/lib/i18n"
import { FolderIcon } from "@/components/icons"

/** Asks only for the new project's name. Enter or 建立 creates it; an empty name creates nothing. */
export function CreateProjectDialog({
  open,
  onOpenChange,
  onCreate,
  finalFocus,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  onCreate: (name: string) => void
  finalFocus?: ComponentProps<typeof ActionDialog>["finalFocus"]
}) {
  const t = useT()
  const [name, setName] = useState("")
  // Focus goes to the name field however the dialog opened, including a drop on the new-project row.
  const field = useRef<HTMLInputElement>(null)
  const create = () => {
    const given = name.split(/\s+/).join(" ").trim()
    if (!given) return
    onCreate(given)
    setName("")
    onOpenChange(false)
  }
  return (
    <ActionDialog
      open={open}
      onOpenChange={(next) => {
        if (!next) setName("")
        onOpenChange(next)
      }}
      title={t.sidebar.newProject}
      action={t.sidebar.create}
      onAction={create}
      initialFocus={field}
      finalFocus={finalFocus}
      className="sm:max-w-md"
    >
      {/* The folder sits in its own cell, centered between the borders (pl-px makes up for the left border). */}
      <div className="relative">
        <span className="pointer-events-none absolute inset-y-px left-0 flex w-9 items-center justify-center border-r border-input pl-px text-muted-foreground">
          <FolderIcon className="size-4" />
        </span>
        <Input
          ref={field}
          value={name}
          placeholder={t.sidebar.projectName}
          aria-label={t.sidebar.projectName}
          onChange={(event) => setName(event.target.value)}
          onKeyDown={(event) => {
            if (isComposing(event.nativeEvent)) return
            if (event.key === "Enter") create()
          }}
          className="h-9 pl-12 focus-visible:ring-0"
        />
      </div>
    </ActionDialog>
  )
}

/** Confirms deleting a project and its conversations. It closes at once and a notice can bring the project back. */
export function DeleteProjectDialog({
  open,
  project,
  onOpenChange,
  onDelete,
}: {
  open: boolean
  project: string
  onOpenChange: (open: boolean) => void
  onDelete: () => void
}) {
  const t = useT()
  return (
    <ActionDialog
      open={open}
      onOpenChange={onOpenChange}
      title={t.sidebar.deleteProjectAsk(project)}
      action={t.sidebar.deleteProject}
      onAction={onDelete}
      destructive
    />
  )
}
