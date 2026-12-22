import {
  Children,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react"
import { useDroppable } from "@dnd-kit/core"
import { useSortable } from "@dnd-kit/sortable"
import { CSS } from "@dnd-kit/utilities"
import { cn } from "cn"

import {
  SidebarMenuButton,
  SidebarMenuItem,
  useSidebarSheet,
} from "@/components/ui/sidebar"
import { Collapsible, CollapsibleContent } from "@/components/ui/collapsible"
import { NameField } from "@/components/sidebar/name-field"
import { PROJECT_PAGE, RETRY_MS, type Conversation } from "@/lib/api"
import { Spinner } from "@/components/ui/spinner"
import { useT } from "@/lib/i18n"
import { reducedMotion } from "@/lib/motion"
import { projectHref } from "@/lib/route"
import {
  ComposeIcon,
  EllipsisIcon,
  FolderIcon,
  FolderOpenIcon,
  FolderPlusIcon,
  MemoryIcon,
  PencilIcon,
  TrashIcon,
} from "@/components/icons"
import { openProjectMemory } from "@/lib/memory"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { carriedBy, NEW_PROJECT, TAKES } from "@/components/sidebar/drag"
import { DROP, FOLD, fold } from "@/components/sidebar/motion"
import type { Lists } from "@/hooks/use-api"

/** Shown when there are no projects; a conversation dropped on it goes into the new one. It opens as the last project
 * folds shut, so the list below moves one way only. */
export function NewProjectRow({
  onCreate,
  opening,
}: {
  onCreate: () => void
  opening: boolean // takes the place of the last project, being deleted
}) {
  const t = useT()
  const { setNodeRef, isOver, active } = useDroppable({ id: NEW_PROJECT })
  const item = useRef<HTMLLIElement | null>(null)
  const [grows] = useState(opening && !reducedMotion())
  useLayoutEffect(() => {
    if (grows && item.current) return fold(item.current, "in", "fold")
  }, [grows])
  return (
    <SidebarMenuItem
      ref={(node) => {
        setNodeRef(node)
        item.current = node
      }}
    >
      <SidebarMenuButton
        className={cn("pl-row-icon", isOver && carriedBy(active) && TAKES)}
        onClick={onCreate}
      >
        <FolderPlusIcon className="shrink-0" />
        {t.sidebar.newProject}
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}

/** A project's row with its conversations under it. While shut, it shows the mark a conversation row would. Drag it to
 * reorder; drop a conversation on it to move it in. */
export function ProjectGroup({
  project,
  name,
  items,
  open,
  held,
  selected,
  onOpen,
  running,
  needsYou,
  unread,
  failed,
  onRename,
  onDelete,
  leaving = false,
  reading,
  lists,
  children,
}: {
  project: string
  name: string
  items: Conversation[]
  open: boolean
  held: boolean // being dragged
  selected: boolean // its home page is open
  reading: number // index of the conversation whose page is open, or -1
  onOpen: (open: boolean) => void
  running: boolean // a conversation in it has a run going
  needsYou: boolean // that run waits for an approval or a takeover
  unread: number // conversations whose latest run ended since the user saw them
  failed: boolean // one of those ended in an error
  onRename: (name: string) => Promise<void>
  onDelete: () => void // confirmed first unless the project is empty
  leaving?: boolean // deleted: the row and its conversations fold shut together
  lists: Lists
  children: ReactNode
}) {
  const t = useT()
  const { read, load } = lists
  const loading = lists.loading(project)
  // Only the first read retries on its own; a later page that fails falls back to Show more.
  const failedRead = lists.failed(project) && !lists.loaded(project)
  const failures = useRef(0)
  useEffect(() => {
    if (!open || leaving) {
      failures.current = 0
      return
    }
    if (!failedRead) {
      failures.current = 0
      read(project)
      return
    }
    if (loading) return
    const timer = window.setTimeout(
      () => {
        failures.current++
        load(project)
      },
      RETRY_MS[Math.min(failures.current, RETRY_MS.length - 1)]
    )
    return () => window.clearTimeout(timer)
  }, [open, leaving, project, read, load, loading, failedRead])
  const { isMobile, setOpenMobile } = useSidebarSheet()
  // Enter or blur saves a changed, nonempty name; Escape cancels.
  const [draft, setDraft] = useState<string | null>(null)
  const commit = () => {
    if (draft === null) return
    const given = draft.split(/\s+/).join(" ").trim()
    setDraft(null)
    if (given && given !== name) void onRename(given)
  }
  // The other projects make room on the same curve the lists fold on (FOLD).
  const {
    setNodeRef,
    setActivatorNodeRef,
    listeners,
    transform,
    transition,
    isDragging,
    isOver,
    active,
  } = useSortable({
    id: project,
    disabled: draft !== null,
    transition: reducedMotion()
      ? null
      : { duration: 200, easing: "cubic-bezier(0.32, 0.72, 0, 1)" },
  })
  // Shut while dragged, so the others make room for one row. It unfolds again as the drop settles (DROP).
  const shown = open && !held
  // Unfold only once the first page is loaded: Base UI measures the panel as it opens, and a spinner's height held the
  // fold to one line. A failed first read unfolds onto the spinner while it retries.
  const unfolded = shown && (lists.loaded(project) || failedRead)
  // A conversation from elsewhere dragged over it outlines it and opens the folder.
  const carried = carriedBy(active)
  const target = isOver && carried !== undefined && carried.project !== project
  const Folder = shown || target ? FolderOpenIcon : FolderIcon
  const working = !shown && running
  const spinning = working && !needsYou
  const mark = spinning
    ? null
    : working
      ? { color: "bg-warning", label: t.sidebar.needsAttention }
      : !shown && unread > 0
        ? {
            color: failed ? "bg-destructive" : "bg-unread",
            label: t.sidebar.newReplies(unread),
          }
        : null
  // Deleted, it folds shut with its conversations, even as the only project, since its replacement row is shorter.
  const item = useRef<HTMLLIElement | null>(null)
  useLayoutEffect(() => {
    const row = item.current
    if (!row || !leaving) return
    return fold(row, "out", "fold")
  }, [leaving])
  return (
    // A plain li, not SidebarMenuItem: hovering one of its conversations mustn't show this row's buttons. While
    // dragged, it holds its landing space invisibly.
    <li
      ref={(node) => {
        setNodeRef(node)
        item.current = node
      }}
      style={{ transform: CSS.Translate.toString(transform), transition }}
      className={cn(
        "relative",
        target && TAKES,
        isDragging && "opacity-0",
        leaving && "pointer-events-none"
      )}
    >
      <Collapsible open={unfolded}>
        <div className="group/menu-item relative">
          <SidebarMenuButton
            // Matches the command icons above: 20px, text color, same column.
            ref={setActivatorNodeRef}
            {...listeners}
            className="pl-row-icon"
            isActive={selected}
            aria-expanded={shown}
            onClick={() => onOpen(!open)}
          >
            <Folder className="shrink-0" />
            {/* The name fades before the trailing mark or buttons. On touch screens the buttons always show. */}
            <span
              className={cn(
                "min-w-0 flex-1 overflow-hidden name-fade text-clip! whitespace-nowrap",
                (spinning || mark) && "name-fade-1",
                "group-hover/menu-item:name-fade-2 group-has-data-popup-open/menu-item:name-fade-2 group-has-[:focus-visible]/menu-item:name-fade-2",
                working
                  ? "[@media(hover:none)]:name-fade-3"
                  : "[@media(hover:none)]:name-fade-2"
              )}
            >
              {name}
            </span>
            {(spinning || mark) && (
              <span
                className={cn(
                  "pointer-events-none absolute inset-y-0 right-row-end flex w-6 items-center justify-center group-hover/menu-item:opacity-0 group-has-data-popup-open/menu-item:opacity-0 group-has-[:focus-visible]/menu-item:opacity-0 pointer-coarse:w-8",
                  working
                    ? "[@media(hover:none)]:right-17"
                    : "[@media(hover:none)]:opacity-0"
                )}
              >
                {spinning ? (
                  <Spinner
                    aria-label={t.sidebar.running}
                    className="text-muted-foreground"
                  />
                ) : (
                  mark && (
                    <span
                      role="img"
                      aria-label={mark.label}
                      className={cn("size-2 rounded-full", mark.color)}
                    />
                  )
                )}
              </span>
            )}
          </SidebarMenuButton>
          {/* Same gap-2.5 as the row, so the name doesn't jump as the field opens. */}
          {draft !== null && (
            <div className="absolute inset-0 z-10 flex items-center gap-2.5 rounded-md bg-sidebar-accent pr-2 pl-row-icon text-sidebar-accent-foreground">
              <Folder className="shrink-0" />
              <NameField
                value={draft}
                label={t.sidebar.projectName}
                onChange={setDraft}
                onSave={commit}
                onCancel={() => setDraft(null)}
                className="h-full min-w-0 flex-1 bg-transparent text-sm outline-none"
              />
            </div>
          )}
          {/* Always shown on touch screens. A click between the buttons goes to the row. */}
          <span className="pointer-events-none absolute inset-y-1 right-row-end flex gap-(--row-slot-gap) group-hover/menu-item:opacity-100 group-has-data-popup-open/menu-item:opacity-100 group-has-[:focus-visible]/menu-item:opacity-100 [@media(hover:hover)]:opacity-0">
            <DropdownMenu>
              <DropdownMenuTrigger
                aria-label={t.sidebar.more}
                className="pointer-events-auto flex w-6 items-center justify-center rounded-xs text-muted-foreground outline-none hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring data-popup-open:bg-sidebar-accent data-popup-open:text-sidebar-accent-foreground pointer-coarse:w-8"
              >
                <EllipsisIcon className="size-[18px]" />
              </DropdownMenuTrigger>
              {/* Returning focus to the button would take it from the name field. */}
              <DropdownMenuContent align="start" finalFocus={false}>
                <DropdownMenuItem onClick={() => setDraft(name)}>
                  <PencilIcon />
                  {t.sidebar.renameProject}
                </DropdownMenuItem>
                <DropdownMenuItem
                  onClick={() => {
                    openProjectMemory(project)
                    if (isMobile) setOpenMobile(false)
                  }}
                >
                  <MemoryIcon />
                  {t.sidebar.projectMemory}
                </DropdownMenuItem>
                <DropdownMenuItem variant="destructive" onClick={onDelete}>
                  <TrashIcon />
                  {t.sidebar.deleteProject}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <a
              href={projectHref(project)}
              aria-label={t.sidebar.newInProject}
              title={t.sidebar.newInProject}
              onClick={() => {
                onOpen(true)
                if (isMobile) setOpenMobile(false)
              }}
              className="pointer-events-auto flex w-6 items-center justify-center rounded-xs text-muted-foreground outline-none hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring pointer-coarse:w-8"
            >
              <ComposeIcon className="size-4" />
            </a>
          </span>
        </div>
        {/* Names line up with the project's through their own padding, so row highlights span the sidebar. */}
        {/* Hidden at once on pick-up, not a commit later: dnd-kit measures the row as the drag starts, and an open
            height would push the lower rows out of the list. */}
        <CollapsibleContent
          className={cn(FOLD, held && "hidden transition-none")}
        >
          {/* pb-1.5 is inside the panel: the panel's own padding would keep it above zero height until it unmounts,
              and the list below would jump. */}
          <ul className="flex min-w-0 flex-col gap-0.5 pt-0.5 pb-1.5 group-data-[collapsible=icon]:hidden">
            {!lists.loaded(project) ? (
              <li className="flex h-8 items-center justify-center">
                <Spinner />
              </li>
            ) : items.length > 0 ? (
              <ProjectRows project={project} reading={reading} lists={lists}>
                {children}
              </ProjectRows>
            ) : (
              <li className="flex h-8 animate-in items-center pr-2 pl-row-nested text-sm text-muted-foreground duration-200 ease-(--ease-out) fade-in motion-reduce:animate-none pointer-coarse:h-10">
                {t.sidebar.noChats}
              </li>
            )}
          </ul>
        </CollapsibleContent>
      </Collapsible>
    </li>
  )
}

/** Five conversations, five more per Show more, plus the open one if further down. Reopening lists five again. */
function ProjectRows({
  project,
  reading,
  lists,
  children,
}: {
  project: string
  reading: number // index of the conversation whose page is open, or -1
  lists: Lists
  children: ReactNode
}) {
  const t = useT()
  const [limit, setLimit] = useState(PROJECT_PAGE)
  const rows = Children.toArray(children)
  const more = lists.more(project) // the runtime has more beyond those given
  // The open conversation alone doesn't get a Show more.
  const appended = reading >= limit
  // Show more opens room for its rows on the drop curve.
  const grown = useRef<{ list: HTMLElement; from: number } | null>(null)
  useLayoutEffect(() => {
    const { list, from } = grown.current ?? {}
    grown.current = null
    if (!list || reducedMotion()) return
    list.style.overflow = "clip"
    const animation = list.animate(
      { height: [`${from}px`, `${list.offsetHeight}px`] },
      DROP
    )
    const done = () => {
      animation.cancel()
      list.style.overflow = ""
    }
    animation.onfinish = done
    return done
  }, [limit])
  return (
    <>
      {rows.slice(0, limit)}
      {appended && rows[reading]}
      {lists.loading(project) ? (
        <li className="flex h-8 items-center justify-center">
          <Spinner />
        </li>
      ) : (
        (rows.length > limit + (appended ? 1 : 0) || more) && (
          <SidebarMenuItem>
            <SidebarMenuButton
              className="pl-row-nested text-muted-foreground"
              onClick={(event) => {
                const list = event.currentTarget.closest("ul")
                if (list) grown.current = { list, from: list.offsetHeight }
                // Fetch only when the loaded rows can't fill the longer list; a reopened project already has them.
                if (more && rows.length < limit + PROJECT_PAGE)
                  lists.load(project)
                setLimit((n) => n + PROJECT_PAGE)
              }}
            >
              {t.sidebar.showMore}
            </SidebarMenuButton>
          </SidebarMenuItem>
        )
      )}
    </>
  )
}
