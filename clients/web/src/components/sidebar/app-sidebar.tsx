import {
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
  type Ref,
  type RefObject,
} from "react"
import { createPortal } from "react-dom"
import {
  DndContext,
  DragOverlay,
  MouseSensor,
  TouchSensor,
  useSensor,
  useSensors,
} from "@dnd-kit/core"
import {
  SortableContext,
  arrayMove,
  verticalListSortingStrategy,
} from "@dnd-kit/sortable"
import { cn } from "cn"

import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupAction,
  SidebarHeader,
  SidebarMenu,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarMenuSkeleton,
  SidebarTrigger,
  useSidebar,
  useSidebarSheet,
} from "@/components/ui/sidebar"
import { ResizeHandle } from "@/components/resize-handle"
import { Collapsible, CollapsibleContent } from "@/components/ui/collapsible"
import { Kbd } from "@/components/ui/kbd"
import {
  isShortcut,
  shortcutAria,
  shortcutLabel,
  type Shortcut,
} from "@/lib/keys"
import { Skeleton } from "@/components/ui/skeleton"
import {
  runningOf,
  waitingSession,
  type Conversation,
  type Project,
  type Status,
} from "@/lib/api"
import { nameOf, placesOf, STARRED, type Place } from "@/lib/conversations"
import { useT } from "@/lib/i18n"
import { iconMotion } from "@/lib/motion"
import { openSettings } from "@/lib/settings"
import { useSession } from "@/lib/session"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { openProject, openRun, runHref } from "@/lib/route"
import type { Lists } from "@/hooks/use-api"
import {
  ComposeIcon,
  FolderPlusIcon,
  GearIcon,
  SearchIcon,
} from "@/components/icons"
import { SearchDialog } from "@/components/search-dialog"
import { SettingsDialog } from "@/components/settings/settings-dialog"
import { ProjectMemoryDialog } from "@/components/memory/project-memory"
import { ConversationItem } from "@/components/sidebar/conversation-item"
import { UserAvatar } from "@/components/sidebar/user-avatar"
import { NewProjectRow, ProjectGroup } from "@/components/sidebar/projects"
import {
  CreateProjectDialog,
  DeleteProjectDialog,
} from "@/components/sidebar/project-dialogs"
import {
  RecentsGroup,
  SectionLabel,
  StarredGroup,
} from "@/components/sidebar/sections"
import {
  alongList,
  byPointer,
  carriedBy,
  collision,
  DraggedConversation,
  HOME,
  DraggedProject,
  NEW_PROJECT,
  RECENTS,
} from "@/components/sidebar/drag"
import { DROP, FOLD, FOLD_DURATION } from "@/components/sidebar/motion"
import { useStoredNames } from "@/hooks/use-stored-names"
import { useStoredWidth } from "@/hooks/use-stored-width"
import { useSidebarLists } from "@/components/sidebar/use-sidebar-lists"

// 設定 is ⌘ , (Ctrl , off a Mac), as in most apps. 新對話 is ⇧ ⌘ O, since ⌘ N opens a browser window. 搜尋 is ⌘ K.
const SETTINGS_SHORTCUT: Shortcut = { key: "," }
const NEW_SHORTCUT: Shortcut = { key: "o", shift: true }
const SEARCH_SHORTCUT: Shortcut = { key: "k" }

/** Show shortcuts in rail tooltips or beside expanded labels; omit them on touch screens. */
function ShortcutItem({
  icon,
  label,
  shortcut,
  ...props
}: {
  icon: ReactNode
  label: string
  shortcut: Shortcut
} & ComponentProps<typeof SidebarMenuButton>) {
  const keys = shortcutLabel(shortcut)
  return (
    <SidebarMenuItem>
      <SidebarMenuButton
        tooltip={{
          children: (
            <>
              {label}
              <Kbd>{keys}</Kbd>
            </>
          ),
        }}
        aria-keyshortcuts={shortcutAria(shortcut)}
        // In the closed rail, a 32px square under the toggle, so closing moves no icon. Not animated: closing drops the
        // labels in the first frame, and opening's moving edge uncovers them.
        className="pl-row-icon group-data-[collapsible=icon]:ml-1 group-data-[collapsible=icon]:size-8! group-data-[collapsible=icon]:p-1.5!"
        {...props}
      >
        {icon}
        {label}
        <Kbd
          row
          className="-mr-1 ml-auto opacity-0 group-hover/menu-item:opacity-100 group-has-[:focus-visible]/menu-item:opacity-100 group-data-[collapsible=icon]:hidden [@media(hover:none)]:hidden"
        >
          {keys}
        </Kbd>
      </SidebarMenuButton>
    </SidebarMenuItem>
  )
}

/** A 32px square, lined up with the rail's icons, and with the rows' trailing buttons when open. */
function SettingsButton({
  className,
  children,
}: {
  className: string
  children: ReactNode
}) {
  const t = useT()
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <button
            type="button"
            aria-label={t.settings.title}
            aria-keyshortcuts={shortcutAria(SETTINGS_SHORTCUT)}
            onClick={() => openSettings()}
            {...iconMotion}
            className={cn(
              "grid size-8 shrink-0 place-items-center rounded-md outline-none hover:bg-sidebar-accent hover:text-sidebar-accent-foreground focus-visible:ring-2 focus-visible:ring-sidebar-ring pointer-coarse:size-10 [&>svg]:col-start-1 [&>svg]:row-start-1",
              className
            )}
          />
        }
      >
        {children}
      </TooltipTrigger>
      <TooltipContent side="right">
        {t.settings.title}
        <Kbd>{shortcutLabel(SETTINGS_SHORTCUT)}</Kbd>
      </TooltipContent>
    </Tooltip>
  )
}

/** The sidebar's edits for the header's menu, so the row folds and moves as it does from its own menu. */
export type ConversationEdits = {
  projects: Pick<Project, "id" | "name">[] // move targets, in the sidebar's order
  remove: (conversation: Conversation) => void
  move: (conversation: Conversation, project: string | null) => void
  star: (conversation: Conversation, starred: boolean) => void
  bringIn: (conversation: Conversation) => void // into a new project named in the dialog
}

const SIDEBAR_MIN = 200
const SIDEBAR_MAX = 480

/** The width lives here, so a resize re-renders only this frame, not the lists inside (passed in as one element). */
function ResizableSidebar({
  finalFocus,
  children,
}: Pick<ComponentProps<typeof Sidebar>, "finalFocus" | "children">) {
  const t = useT()
  const [width, setWidth] = useStoredWidth("sidebar-width", 256)
  const { isMobile, state, setOpen } = useSidebar()
  return (
    <Sidebar finalFocus={finalFocus} width={width}>
      {children}
      {/* Also on the closed rail, so a drag can reopen a sidebar it snapped shut. */}
      {!isMobile && (
        <ResizeHandle
          from="left"
          width={width}
          min={SIDEBAR_MIN}
          max={SIDEBAR_MAX}
          onWidth={setWidth}
          label={t.sidebar.resize}
          className="-right-1.5"
          collapsed={state === "collapsed"}
          onCollapsed={(collapsed) => setOpen(!collapsed)}
        />
      )}
    </Sidebar>
  )
}

export function AppSidebar({
  conversations,
  conversationsFailed,
  lists,
  status,
  offline,
  openConversation,
  selectedProject,
  isNew,
  onDelete,
  onRename,
  onMove,
  onStar,
  projects: made,
  onCreateProject,
  onRenameProject,
  onDeleteProject,
  composer,
  edits,
}: {
  edits: Ref<ConversationEdits>
  composer: RefObject<HTMLTextAreaElement | null> // where 新對話 puts the caret
  conversations: Conversation[] | null
  conversationsFailed: boolean // it reloads once the runtime is back
  lists: Lists
  status: Status | null
  offline: boolean
  openConversation: string | null
  selectedProject: string | null // the project whose home is open
  isNew: (conversation: string, ended: number | null) => boolean // its latest run ended since the user last saw it
  // Deletes a conversation, or a project with all its conversations; true once done.
  onDelete: (
    conversations: string[],
    project: string | null
  ) => Promise<boolean>
  onRename: (
    conversation: string,
    title: string
  ) => Promise<{ title: string } | null>
  onMove: (
    conversation: string,
    project: string | null
  ) => Promise<{ project: string | null } | null>
  onStar: (conversation: string, starred: boolean) => Promise<boolean> // true once done
  projects: Project[] | null // empty ones too
  onCreateProject: (name: string) => Promise<Project | null>
  onRenameProject: (project: string, name: string) => Promise<Project | null>
  onDeleteProject: (project: string) => Promise<unknown>
}) {
  const t = useT()
  const { user } = useSession()
  // Not the sidebar's open state, so opening and closing it on desktop re-renders none of the lists.
  const { isMobile, setOpenMobile } = useSidebarSheet()
  const [searchOpen, setSearchOpen] = useState(false)
  const searchedNew = useRef(false) // 新對話 picked in search: focus the composer as the search closes
  // ⌘K has no button to return focus to.
  const searchedFrom = useRef<HTMLElement | null>(null)
  const noteFocus = () => {
    const active = document.activeElement
    if (active instanceof HTMLElement && !active.closest("[role=dialog]"))
      searchedFrom.current = active
  }
  // 新對話 focuses the composer even when its page is already open (it isn't remounted). On a phone the closing
  // sheet gives focus to the composer instead of its toggle.
  const choseNew = useRef(false)
  const onNew = () => {
    if (!isMobile) return composer.current?.focus()
    choseNew.current = true
    setOpenMobile(false)
  }
  const sheetFocus = () => {
    const chose = choseNew.current
    choseNew.current = false
    return chose ? (composer.current ?? true) : true
  }
  const {
    starred,
    projects,
    names,
    recents,
    closing,
    left,
    opened,
    setOpened,
    setOrder,
    remove,
    deleteProject,
    move,
    star,
    createProject,
    renameProject,
  } = useSidebarLists({
    conversations,
    projects: made,
    selectedProject,
    onDelete,
    onMove,
    onStar,
    onCreateProject,
    onRenameProject,
    onDeleteProject,
  })
  // Kept until DROP and FOLD finish; dnd-kit doesn't report a drop's end when nothing moves, so we wait it out.
  // Clearing it mid-unfold re-renders the sidebar and drops frames.
  const [dragged, setDragged] = useState<string | null>(null)
  // True from pick-up to drop: projects stay shut (ProjectGroup) and no row lights up under the pointer.
  const [sorting, setSorting] = useState(false)
  const landing = useRef(0) // timer for the last drop to settle; the next project drag cancels it
  const land = () => {
    landing.current = window.setTimeout(
      () => setDragged(null),
      DROP.duration + FOLD_DURATION
    )
  }
  const [carried, setCarried] = useState<Conversation | null>(null)
  // Whether the pointer is over a drop target. If not, the chip is faint and a drop or Escape sends it home (HOME).
  // Kept past the drop, which reads it while the chip animates.
  const [aimed, setAimed] = useState(false)
  // Shows the grabbing cursor everywhere while dragging (index.css).
  const grab = (dragging: boolean) =>
    document.documentElement.toggleAttribute("data-dragging", dragging)
  const sensors = useSensors(
    // A press that moves drags. On touch screens a drag needs a held press, so a swipe still scrolls.
    useSensor(MouseSensor, { activationConstraint: { distance: 4 } }),
    useSensor(TouchSensor, {
      activationConstraint: { delay: 250, tolerance: 5 },
    })
  )
  const [folded, setFolded] = useStoredNames("folded-sections")
  const [creating, setCreating] = useState(false)
  // Dropped on the new-project row; moves in once the project is named.
  const [bringing, setBringing] = useState<Conversation | null>(null)
  const opensMade = useRef(false) // a project was created and opened: focus its composer as the dialog closes
  const bringIn = (conversation: Conversation) => {
    setBringing(conversation)
    setCreating(true)
  }
  // Kept while the delete dialog closes, so its text stays.
  const [condemned, setCondemned] = useState<[string, Conversation[]] | null>(
    null
  )
  const [asking, setAsking] = useState(false)
  const list = useRef<HTMLDivElement>(null)
  const [starting, setStarting] = useState(true) // still within the placeholder's entrance delay
  useEffect(() => {
    const timer = window.setTimeout(() => setStarting(false), 500)
    return () => window.clearTimeout(timer)
  }, [])

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (isShortcut(event, SETTINGS_SHORTCUT)) {
        event.preventDefault()
        openSettings()
      } else if (isShortcut(event, SEARCH_SHORTCUT)) {
        event.preventDefault()
        noteFocus()
        setSearchOpen((open) => !open)
      } else if (isShortcut(event, NEW_SHORTCUT)) {
        event.preventDefault()
        openRun(null)
        // As 新對話 does, even when that page is already open.
        composer.current?.focus()
      }
    }
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [composer])

  const waiting = waitingSession(status)
  // No projects once the deleted ones fold shut; the new-project row shows meanwhile.
  const none = projects.length === closing.length
  // Unfolded when empty, so the next project created is in view.
  if (conversations !== null && none && folded.includes("projects"))
    setFolded("projects", false)
  const unreadOf = (items: Conversation[]) =>
    items.filter(
      (conversation) =>
        conversation.id !== openConversation &&
        isNew(conversation.id, conversation.latest.ended)
    )
  const ids = useMemo(() => projects.map(([project]) => project), [projects])
  const choices = useMemo(
    () => ids.map((id) => ({ id, name: names[id] ?? "" })),
    [ids, names]
  )
  useImperativeHandle(edits, () => ({
    projects: choices,
    remove,
    move,
    star,
    bringIn,
  }))
  const isRunning = (conversation: Conversation) =>
    runningOf(status, { thread: conversation.id }) !== null
  const isWaiting = (conversation: Conversation) =>
    conversation.id === waiting?.thread
  // The copy left behind closes up while the new place opens. One listed in both places (starred) stays put.
  const movingIn = (conversation: Conversation, place: Place) =>
    left.some(
      (each) => each.id === conversation.id && !placesOf(each).includes(place)
    )
  const row = (conversation: Conversation, place: Place) => (
    <ConversationItem
      key={conversation.id}
      conversation={conversation}
      inset={place !== STARRED && place !== null}
      apart={place === STARRED}
      moving={
        left.includes(conversation)
          ? "out"
          : movingIn(conversation, place)
            ? "in"
            : undefined
      }
      arriving={lists.arrived.has(conversation.id)}
      active={isRunning(conversation)}
      needsYou={isWaiting(conversation)}
      fresh={isNew(conversation.id, conversation.latest.ended)}
      selected={conversation.id === openConversation}
      projects={choices}
      onDelete={remove}
      onRename={onRename}
      onMove={move}
      onStar={star}
      onNewProject={bringIn}
    />
  )

  const notice =
    conversations === null && conversationsFailed && t.sidebar.loadFailed

  return (
    // One drag context: projects reorder within their list, conversations move between lists.
    <DndContext
      sensors={sensors}
      collisionDetection={collision}
      modifiers={[alongList, byPointer]}
      onDragStart={({ active }) => {
        grab(true)
        const conversation = carriedBy(active)
        if (conversation) {
          setCarried(conversation)
          setAimed(false)
        } else {
          window.clearTimeout(landing.current)
          setDragged(String(active.id))
          setSorting(true)
        }
      }}
      onDragOver={({ active, over }) => {
        const conversation = carriedBy(active)
        if (conversation)
          setAimed(
            over !== null && over.id !== (conversation.project ?? RECENTS)
          )
      }}
      onDragCancel={() => {
        // Otherwise Escape leaves a focus ring on the row the press focused.
        if (document.activeElement instanceof HTMLElement)
          document.activeElement.blur()
        grab(false)
        setCarried(null)
        setSorting(false)
        land()
      }}
      onDragEnd={({ active, over }) => {
        grab(false)
        setCarried(null)
        setSorting(false)
        const conversation = carriedBy(active)
        if (conversation) {
          if (over?.id === NEW_PROJECT) {
            setBringing(conversation)
            // dnd-kit clears text selections until 50 ms after a drop, which would take the name field's caret.
            setTimeout(() => setCreating(true), 50)
          } else if (over)
            void move(
              conversation,
              over.id === RECENTS ? null : String(over.id)
            )
          return
        }
        land()
        if (!over || active.id === over.id) return
        setOrder((list) =>
          arrayMove(
            list,
            list.indexOf(String(active.id)),
            list.indexOf(String(over.id))
          )
        )
      }}
    >
      {/* Open or closed, the rail's 20px icons stay centred 28px from the left edge. */}
      <ResizableSidebar finalFocus={sheetFocus}>
        {/* The toggle lines up with the page header's buttons (36px). In the closed rail it's a 32px square like the
            commands below; the margins keep the icons in place. */}
        <SidebarHeader className="relative pt-1 pb-2 md:pt-3.5">
          <SidebarTrigger className="m-0.5 size-9 transition-[width,height,margin] duration-300 ease-(--ease-drawer) group-data-[collapsible=icon]:my-1 group-data-[collapsible=icon]:ml-1 group-data-[collapsible=icon]:size-8 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground dark:hover:bg-sidebar-accent" />
          <SidebarMenu>
            <ShortcutItem
              icon={<ComposeIcon />}
              label={t.sidebar.new}
              {...iconMotion}
              shortcut={NEW_SHORTCUT}
              isActive={!openConversation && !selectedProject}
              render={<a href={runHref(null)} />}
              onClick={onNew}
            />
            <ShortcutItem
              icon={<SearchIcon />}
              label={t.sidebar.search}
              {...iconMotion}
              shortcut={SEARCH_SHORTCUT}
              onClick={() => {
                noteFocus()
                setSearchOpen(true)
              }}
            />
          </SidebarMenu>
        </SidebarHeader>

        <SidebarContent
          // No row hover while dragging, so only the drop target lights up. dnd-kit listens on the document, so the
          // drag needs no pointer events here.
          className={cn(
            "scroll-fade overflow-x-hidden pt-2 group-data-[collapsible=icon]:*:hidden",
            (carried || sorting) && "pointer-events-none"
          )}
          ref={list}
        >
          <div className="flex flex-1 flex-col gap-4">
            {notice && (
              // As wide as the open sidebar, so opening uncovers the text instead of re-wrapping it every frame. The
              // list is 1px narrower (the border) and clips that pixel.
              <p className="m-auto w-(--sidebar-width) shrink-0 px-4 py-2 text-center text-xs text-balance text-muted-foreground">
                {notice}
              </p>
            )}
            {conversations === null && !conversationsFailed && (
              // Loading placeholder, delayed on page start so fast loads don't flash it. h-0 so its rows don't stretch
              // the list and make the sidebar scroll.
              <div
                aria-hidden
                className={cn(
                  "flex h-0 grow flex-col gap-3 overflow-hidden",
                  starting &&
                    "animate-in delay-300 duration-200 ease-(--ease-out) fill-mode-both fade-in"
                )}
              >
                {[
                  { rows: 1, icon: true },
                  // A row plus its gap is 34px: enough rows to fill the window.
                  { rows: Math.ceil(window.innerHeight / 34), icon: false },
                ].map(({ rows, icon }, group) => (
                  <SidebarGroup
                    key={group}
                    className="py-0 motion-safe:animate-pulse"
                  >
                    <div className="flex h-8 items-center pr-2 pl-row-text">
                      <Skeleton className="h-3 w-12" />
                    </div>
                    <SidebarMenu>
                      {Array.from({ length: rows }, (_, index) => (
                        <SidebarMenuItem key={index}>
                          <SidebarMenuSkeleton
                            showIcon={icon}
                            className={cn(
                              "h-8 pointer-coarse:h-10",
                              !icon && "pl-row-text"
                            )}
                          />
                        </SidebarMenuItem>
                      ))}
                    </SidebarMenu>
                  </SidebarGroup>
                ))}
              </div>
            )}
            {/* Starred first, from any project. */}
            {starred.length > 0 && (
              <StarredGroup
                open={!folded.includes("starred")}
                onOpen={(open) => setFolded("starred", !open)}
                moving={
                  starred.every((conversation) => left.includes(conversation))
                    ? "out"
                    : starred.every((conversation) =>
                          movingIn(conversation, STARRED)
                        )
                      ? "in"
                      : undefined
                }
              >
                {starred.map((conversation) => row(conversation, STARRED))}
              </StarredGroup>
            )}
            {/* Projects stay shut unless opened, which keeps eval runs out of the way. */}
            {conversations !== null && (
              <SidebarGroup className="py-0">
                {/* Its own hover group, so hovering a project doesn't show this button. */}
                <div className="group/heading relative">
                  {/* With no projects there's nothing to fold: the new-project row stays. */}
                  <SectionLabel
                    label={t.sidebar.projects}
                    open={!folded.includes("projects")}
                    onOpen={
                      none ? undefined : (open) => setFolded("projects", !open)
                    }
                  />
                  {!none && (
                    <SidebarGroupAction
                      aria-label={t.sidebar.newProject}
                      onClick={() => setCreating(true)}
                      className="top-1 right-row-end size-6 rounded-xs text-muted-foreground group-hover/heading:opacity-100 focus-visible:opacity-100 pointer-coarse:top-0 pointer-coarse:size-8 [&>svg]:size-4 [@media(hover:hover)]:opacity-0"
                    >
                      {/* size-4 picks the 16px stroke (index.css); the button sets the size. */}
                      <FolderPlusIcon className="size-4" />
                    </SidebarGroupAction>
                  )}
                </div>
                <Collapsible open={!folded.includes("projects")}>
                  <CollapsibleContent className={FOLD}>
                    <SortableContext
                      items={ids}
                      strategy={verticalListSortingStrategy}
                    >
                      <SidebarMenu>
                        {projects.map(([project, items]) => (
                          <ProjectGroup
                            key={project}
                            project={project}
                            name={names[project] ?? ""}
                            items={items}
                            open={opened.includes(project)}
                            held={sorting && project === dragged}
                            selected={project === selectedProject}
                            reading={items.findIndex(
                              (conversation) =>
                                conversation.id === openConversation
                            )}
                            onOpen={(open) => setOpened(project, open)}
                            running={items.some(isRunning)}
                            needsYou={items.some(isWaiting)}
                            unread={unreadOf(items).length}
                            failed={unreadOf(items).some(
                              (conversation) => conversation.latest.failed
                            )}
                            onRename={(name) => renameProject(project, name)}
                            onDelete={() => {
                              // An empty project is deleted without asking.
                              if (items.length === 0 && lists.loaded(project))
                                return void deleteProject(project, items)
                              setCondemned([project, items])
                              setAsking(true)
                            }}
                            leaving={closing.some(([id]) => id === project)}
                            lists={lists}
                          >
                            {items.map((conversation) =>
                              row(conversation, project)
                            )}
                          </ProjectGroup>
                        ))}
                        {none && (
                          <NewProjectRow
                            onCreate={() => setCreating(true)}
                            opening={closing.length > 0}
                          />
                        )}
                      </SidebarMenu>
                    </SortableContext>
                  </CollapsibleContent>
                </Collapsible>
              </SidebarGroup>
            )}
            {/* Also while a project conversation is dragged and the recents are empty, as a drop target. */}
            {(recents.length > 0 ||
              (carried !== null && carried.project !== null)) && (
              <RecentsGroup
                open={!folded.includes("recents")}
                onOpen={(open) => setFolded("recents", !open)}
                lists={lists}
                scroller={list}
              >
                {recents.map((conversation) => row(conversation, null))}
              </RecentsGroup>
            )}
          </div>
        </SidebarContent>

        {/* Who is signed in, beside the settings (where signing out is). */}
        <SidebarFooter className="relative overflow-hidden">
          <SidebarMenu>
            <SidebarMenuItem>
              {/* As wide as the open row, so opening uncovers the gear in place. */}
              <div className="flex items-center md:w-[calc(var(--sidebar-width)-var(--spacing)*4)]">
                <div className="flex h-8 min-w-0 flex-1 items-center gap-2 pl-2 text-sm group-data-[collapsible=icon]:hidden pointer-coarse:h-10">
                  {user && (
                    <>
                      <UserAvatar id={user.id} className="size-6 shrink-0" />
                      <span className="truncate">{user.name}</span>
                    </>
                  )}
                </div>
                <SettingsButton className="mr-row-end size-6 rounded-xs group-data-[collapsible=icon]:hidden pointer-coarse:mr-0 pointer-coarse:size-10 pointer-coarse:rounded-md">
                  <GearIcon className="size-5" />
                </SettingsButton>
                {/* The rail's button keeps the avatar in place, so closing swaps nothing visible. */}
                <SettingsButton className="group/settings ml-1 hidden group-data-[collapsible=icon]:grid [&>svg]:transition-[opacity,scale,filter] [&>svg]:duration-200 [&>svg]:ease-(--ease-out) motion-reduce:[&>svg]:transition-none">
                  {user && (
                    <UserAvatar
                      id={user.id}
                      className="size-6 group-[:is(:hover,:focus-visible)]/settings:scale-50 group-[:is(:hover,:focus-visible)]/settings:opacity-0 group-[:is(:hover,:focus-visible)]/settings:blur-xs"
                    />
                  )}
                  <GearIcon
                    className={cn(
                      "size-5",
                      user &&
                        "scale-50 opacity-0 blur-xs group-[:is(:hover,:focus-visible)]/settings:scale-100 group-[:is(:hover,:focus-visible)]/settings:opacity-100 group-[:is(:hover,:focus-visible)]/settings:blur-none"
                    )}
                  />
                </SettingsButton>
              </div>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarFooter>
      </ResizableSidebar>
      {/* Outside the sidebar too, so ⌘K works anywhere. */}
      <SearchDialog
        open={searchOpen}
        onOpenChange={setSearchOpen}
        conversations={conversations ?? []}
        names={names}
        newShortcut={NEW_SHORTCUT}
        onNew={() => {
          searchedNew.current = true
          openRun(null)
          if (isMobile) setOpenMobile(false)
        }}
        onNewProject={() => setCreating(true)}
        onOpen={() => isMobile && setOpenMobile(false)}
        finalFocus={() => {
          const chose = searchedNew.current
          searchedNew.current = false
          const from = searchedFrom.current
          if (!chose && from?.isConnected && from !== document.body) return from
          // No element to return to: focus the composer, except on a phone, where that would raise the keyboard.
          return chose || !isMobile ? (composer.current ?? true) : true
        }}
      />
      {/* Outside the sidebar, which on a phone is a sheet that unmounts when closed, so ⌘, works anywhere. */}
      <SettingsDialog status={status} offline={offline} />
      {/* Outside the sheet, like the settings. */}
      <ProjectMemoryDialog names={names} />
      {/* Outside the sheet too: nested in it on a phone, they'd have no backdrop and presses would reach the sheet. */}
      <CreateProjectDialog
        open={creating}
        onOpenChange={(open) => {
          setCreating(open)
          if (!open) setBringing(null)
        }}
        onCreate={async (name) => {
          // Created for a conversation dropped on the new-project row: move it in and stay on the current page.
          const brought = bringing
          opensMade.current = brought === null
          const project = await createProject(name)
          if (project === null) return
          if (brought) return void move(brought, project)
          openProject(project)
          if (isMobile) setOpenMobile(false)
        }}
        // The new project's composer, not the opening button (which would show a focus ring after keyboard use).
        finalFocus={() => {
          const opened = opensMade.current
          opensMade.current = false
          return opened ? (composer.current ?? true) : true
        }}
      />
      <DeleteProjectDialog
        open={asking}
        project={condemned ? (names[condemned[0]] ?? "") : ""}
        onOpenChange={setAsking}
        onDelete={() => {
          setAsking(false)
          if (condemned)
            void deleteProject(...condemned, lists.loaded(condemned[0]))
        }}
      />
      {/* Portaled so no folding list clips it. A chip nothing took goes home (HOME); a taken one vanishes. It ignores
          the pointer: on a phone, releasing on it would count as a press outside the sheet, and the next click would
          close it. */}
      {createPortal(
        <DragOverlay
          className="pointer-events-none"
          dropAnimation={dragged !== null ? DROP : aimed ? null : HOME}
          style={
            carried ? { height: "auto", width: "auto" } : { height: "auto" }
          }
        >
          {carried ? (
            <DraggedConversation name={nameOf(carried)} faint={!aimed} />
          ) : (
            dragged !== null && <DraggedProject name={names[dragged] ?? ""} />
          )}
        </DragOverlay>,
        document.body
      )}
    </DndContext>
  )
}
