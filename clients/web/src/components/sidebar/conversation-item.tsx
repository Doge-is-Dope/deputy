import { memo, useLayoutEffect, useRef } from "react"
import { useDraggable } from "@dnd-kit/core"
import { cn } from "cn"

import {
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebarSheet,
} from "@/components/ui/sidebar"
import { Spinner } from "@/components/ui/spinner"
import type { Conversation, Project } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { runHref } from "@/lib/route"
import {
  EllipsisIcon,
  FolderIcon,
  FolderPlusIcon,
  FolderRemoveIcon,
  PencilIcon,
  StarIcon,
  StarOffIcon,
  TrashIcon,
} from "@/components/icons"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuSub,
  DropdownMenuSubTrigger,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { NameField } from "@/components/sidebar/name-field"
import { ConversationName } from "@/components/sidebar/conversation-name"
import { fold } from "@/components/sidebar/motion"
import { useRename } from "@/hooks/use-rename"

/** A conversation's row. Its trailing slot shows one thing, by priority: needs the user, running, failed or unread,
 * then the menu. Memoized, with callbacks that take the conversation, so a sidebar re-render skips unchanged rows. */
export const ConversationItem = memo(function ConversationItem({
  conversation,
  active,
  needsYou,
  fresh,
  selected,
  inset = false,
  apart = false,
  moving,
  arriving = false,
  projects,
  onDelete,
  onRename,
  onMove,
  onStar,
  onNewProject,
}: {
  conversation: Conversation
  inset?: boolean // in a project: name indented, highlight full width
  apart?: boolean // in the starred list, so the conversation may also have a row in its project
  moving?: "in" | "out" // just moved: the row opens here, or closes up
  arriving?: boolean // loaded with the list's next page: the row comes in where the placeholder was
  active: boolean
  needsYou: boolean // its run waits for an approval or a takeover
  fresh: boolean // its latest run ended since the user last saw it
  selected: boolean
  projects: Pick<Project, "id" | "name">[] // move targets
  onDelete: (conversation: Conversation) => void
  onRename: (id: string, title: string) => Promise<{ title: string } | null>
  onMove: (conversation: Conversation, project: string | null) => void
  onStar: (conversation: Conversation, starred: boolean) => void
  onNewProject: (conversation: Conversation) => void // move it into a new project
}) {
  const t = useT()
  const { isMobile, setOpenMobile } = useSidebarSheet()
  const {
    draft,
    setDraft,
    title: name,
    renames,
    start: rename,
    cancel,
    commit,
  } = useRename(conversation, onRename)
  const mark = active
    ? needsYou
      ? { color: "bg-warning", label: t.sidebar.needsAttention }
      : null
    : fresh && !selected
      ? conversation.latest.failed
        ? { color: "bg-destructive", label: t.sidebar.failed }
        : { color: "bg-unread", label: t.sidebar.unread }
      : null
  const actionable = !active
  // Draggable onto a project or the recents, but not from Starred, where a drop would show no change. Starred rows
  // use their own id: dnd-kit keeps one entry per id, so unmounting one row would remove the other's.
  const { setNodeRef, listeners, isDragging } = useDraggable({
    id: `${apart ? "starred" : "conversation"}:${conversation.id}`,
    data: { conversation },
    disabled: draft !== null || moving === "out" || apart,
  })
  // When moved or deleted, the row opens or closes up. The only row in a list fades instead.
  const item = useRef<HTMLLIElement>(null)
  useLayoutEffect(() => {
    const row = item.current
    if (!row || !moving) return
    return fold(row, moving, "fade")
  }, [moving])

  return (
    <SidebarMenuItem
      ref={item}
      className={cn(
        arriving && "arrive-row",
        moving === "out" && "pointer-events-none"
      )}
    >
      <SidebarMenuButton
        ref={setNodeRef}
        {...listeners}
        className={cn(
          inset ? "pl-row-nested" : "pl-row-text",
          // Faint while its chip is dragged, and back to full as the chip returns (HOME).
          "transition-[width,height,padding,opacity]",
          isDragging && "opacity-50"
        )}
        isActive={selected}
        render={<a href={runHref(conversation.id)} />}
        onClick={() => isMobile && setOpenMobile(false)}
      >
        {/* A long title fades out rather than ending in an ellipsis, short of the trailing slot when in use. */}
        <span
          className={cn(
            "min-w-0 flex-1 overflow-hidden name-fade text-clip! whitespace-nowrap",
            (mark || active) && "name-fade-1",
            actionable &&
              "group-hover/menu-item:name-fade-1 group-has-data-popup-open/menu-item:name-fade-1 group-has-[:focus-visible]/menu-item:name-fade-1 [@media(hover:none)]:name-fade-1"
          )}
        >
          <ConversationName
            key={renames}
            name={name}
            placeholder={conversation.goal || conversation.id}
            naming={active && name === null}
          />
        </span>
        {/* Inside the link so its label is announced. On an idle row it makes way for the menu button. */}
        {(mark || active) && (
          <span
            className={cn(
              "pointer-events-none absolute inset-y-0 right-row-end flex w-6 items-center justify-center pointer-coarse:w-8",
              actionable &&
                "group-hover/menu-item:opacity-0 group-has-data-popup-open/menu-item:opacity-0 group-has-[:focus-visible]/menu-item:opacity-0 [@media(hover:none)]:opacity-0"
            )}
          >
            {mark ? (
              <span
                role="img"
                aria-label={mark.label}
                className={cn("size-2 rounded-full", mark.color)}
              />
            ) : (
              <Spinner
                aria-label={t.sidebar.running}
                className="text-muted-foreground"
              />
            )}
          </span>
        )}
      </SidebarMenuButton>
      {/* Opaque, so the name underneath doesn't show through as characters are deleted. */}
      {draft !== null && (
        <NameField
          value={draft}
          label={t.sidebar.renameConversation}
          onChange={setDraft}
          onSave={commit}
          onCancel={cancel}
          className={cn(
            "absolute inset-0 z-10 h-full w-full rounded-md bg-(--sidebar-accent-solid) pr-2 text-sm text-sidebar-accent-foreground outline-none",
            inset ? "pl-row-nested" : "pl-row-text"
          )}
        />
      )}
      {actionable && draft === null && (
        <ConversationMenu
          conversation={conversation}
          projects={projects}
          onRename={rename}
          onDelete={onDelete}
          onMove={onMove}
          onStar={onStar}
          onNewProject={onNewProject}
        />
      )}
    </SidebarMenuItem>
  )
})

type ConversationMenuProps = {
  conversation: Conversation
  projects: Pick<Project, "id" | "name">[]
  onRename: () => void // opens the name field
  onDelete: (conversation: Conversation) => void
  onMove: (conversation: Conversation, project: string | null) => void
  onStar: (conversation: Conversation, starred: boolean) => void
  onNewProject: (conversation: Conversation) => void
}

/** Memoized apart from the row because a drag re-renders every row as it starts and ends, and the menus are most of
 * a row's cost. */
const ConversationMenu = memo(function ConversationMenu(
  props: ConversationMenuProps
) {
  const t = useT()
  return (
    <DropdownMenu>
      <DropdownMenuTrigger
        aria-label={t.sidebar.more}
        className="absolute inset-y-1 right-row-end flex w-6 items-center justify-center rounded-xs text-muted-foreground outline-none group-hover/menu-item:opacity-100 group-has-[:focus-visible]/menu-item:opacity-100 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring data-popup-open:bg-sidebar-accent data-popup-open:text-sidebar-accent-foreground data-popup-open:opacity-100 pointer-coarse:w-8 [@media(hover:hover)]:opacity-0"
      >
        <EllipsisIcon className="size-[18px]" />
      </DropdownMenuTrigger>
      {/* Focus doesn't return to the button (finalFocus) because the rename field takes it. */}
      <DropdownMenuContent align="start" finalFocus={false}>
        <ConversationMenuItems {...props} />
      </DropdownMenuContent>
    </DropdownMenu>
  )
})

/** A conversation's menu items, shared by its row and the page header. */
export function ConversationMenuItems({
  conversation,
  projects,
  onRename,
  onDelete,
  onMove,
  onStar,
  onNewProject,
}: ConversationMenuProps) {
  const t = useT()
  const others = projects.filter(
    (project) => project.id !== conversation.project
  )
  const own = projects.find((project) => project.id === conversation.project)
  return (
    <>
      <DropdownMenuItem onClick={onRename}>
        <PencilIcon />
        {t.sidebar.renameConversation}
      </DropdownMenuItem>
      <DropdownMenuItem
        onClick={() => onStar(conversation, !conversation.starred)}
      >
        {conversation.starred ? <StarOffIcon /> : <StarIcon />}
        {conversation.starred ? t.sidebar.unstar : t.sidebar.star}
      </DropdownMenuItem>
      <DropdownMenuSub>
        <DropdownMenuSubTrigger>
          <FolderIcon />
          {t.sidebar.project}
        </DropdownMenuSubTrigger>
        <DropdownMenuContent
          side="inline-end"
          align="start"
          sideOffset={0}
          alignOffset={-4}
          className="max-w-60"
        >
          <DropdownMenuItem onClick={() => onNewProject(conversation)}>
            <FolderPlusIcon />
            {t.sidebar.newProject}
          </DropdownMenuItem>
          {others.length > 0 && <DropdownMenuSeparator />}
          {others.map((project) => (
            <DropdownMenuItem
              key={project.id}
              onClick={() => onMove(conversation, project.id)}
            >
              <FolderIcon />
              <span className="truncate">{project.name}</span>
            </DropdownMenuItem>
          ))}
          {own !== undefined && (
            <>
              <DropdownMenuSeparator />
              <DropdownMenuItem onClick={() => onMove(conversation, null)}>
                <FolderRemoveIcon />
                <span className="truncate">
                  {t.sidebar.removeFromProject(own.name)}
                </span>
              </DropdownMenuItem>
            </>
          )}
        </DropdownMenuContent>
      </DropdownMenuSub>
      <DropdownMenuItem
        variant="destructive"
        onClick={() => onDelete(conversation)}
      >
        <TrashIcon />
        {t.sidebar.deleteConversation}
      </DropdownMenuItem>
    </>
  )
}
