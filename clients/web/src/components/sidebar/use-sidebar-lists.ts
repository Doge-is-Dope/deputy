import { useMemo, useState } from "react"

import type { Conversation, Project } from "@/lib/api"
import { sectionsOf } from "@/lib/conversations"
import { reducedMotion } from "@/lib/motion"
import { openRun } from "@/lib/route"
import { DROP } from "@/components/sidebar/motion"
import { useStoredNames } from "@/hooks/use-stored-names"

/** The sidebar's starred, project and recent lists, showing edits before the runtime confirms them. Removed rows
 * close up in place (`left`, `closing`); a failed edit is undone. */
export function useSidebarLists({
  conversations,
  projects: made,
  selectedProject,
  onDelete,
  onMove,
  onStar,
  onCreateProject,
  onRenameProject,
  onDeleteProject,
}: {
  conversations: Conversation[] | null
  projects: Project[] | null // empty ones too
  selectedProject: string | null
  onDelete: (
    conversations: string[],
    project: string | null
  ) => Promise<boolean>
  onMove: (
    conversation: string,
    project: string | null
  ) => Promise<{ project: string | null } | null>
  onStar: (conversation: string, starred: boolean) => Promise<boolean>
  onCreateProject: (name: string) => Promise<Project | null>
  onRenameProject: (project: string, name: string) => Promise<Project | null>
  onDeleteProject: (project: string) => Promise<unknown>
}) {
  const [opened, setOpened] = useStoredNames("opened-projects")
  // Set by dragging, newest first. Moving a conversation in or out doesn't reorder.
  const [order, , setOrder] = useStoredNames("project-order")
  // Renames not yet in the runtime's list (id → new name), cleared once listed or failed.
  const [renamed, setRenamed] = useState<Record<string, string>>({})
  const named = Object.keys(renamed).filter(
    (id) => made?.find((project) => project.id === id)?.name === renamed[id]
  )
  if (named.length > 0)
    setRenamed((map) =>
      Object.fromEntries(
        Object.entries(map).filter(([id]) => !named.includes(id))
      )
    )
  // Moves not yet in the list (id → project, null for recents). Cleared once the list agrees or lacks the row, or the
  // move fails.
  const [placed, setPlaced] = useState<Record<string, string | null>>({})
  const landed = Object.keys(placed).filter((id) => {
    const listed = conversations?.find((conversation) => conversation.id === id)
    return listed === undefined || listed.project === placed[id]
  })
  if (landed.length > 0)
    setPlaced((map) =>
      Object.fromEntries(
        Object.entries(map).filter(([id]) => !landed.includes(id))
      )
    )
  // Moved or deleted conversations, kept in place while their row closes up (ConversationItem's moving).
  const [left, setLeft] = useState<Conversation[]>([])
  // Deletes not yet in the list. Cleared once the list no longer has them; undone if the delete fails.
  const [removed, setRemoved] = useState<string[]>([])
  const purged = removed.filter(
    (id) => !conversations?.some((conversation) => conversation.id === id)
  )
  if (purged.length > 0)
    setRemoved((ids) => ids.filter((id) => !purged.includes(id)))
  // Deleted projects (id, conversations, name), kept while they fold shut (ProjectGroup's leaving).
  const [closing, setClosing] = useState<[string, Conversation[], string][]>([])
  // Project deletes not yet in the runtime's list; undone if the delete fails.
  const [deleting, setDeleting] = useState<string[]>([])
  const erased = deleting.filter(
    (id) => !made?.some((project) => project.id === id)
  )
  if (erased.length > 0) {
    setDeleting((ids) => ids.filter((id) => !erased.includes(id)))
    setOrder((list) => list.filter((id) => !erased.includes(id)))
  }
  // Each project's name: a pending rename, else the runtime's, else the one it had while it folds shut.
  const names = useMemo(
    () =>
      Object.fromEntries([
        ...closing.map(([id, , name]) => [id, name]),
        ...(made ?? []).map((project) => [project.id, project.name]),
        ...Object.entries(renamed),
      ]) as Record<string, string>,
    [closing, made, renamed]
  )
  const {
    starred,
    projects: listed,
    recents,
  } = useMemo(() => {
    const known = new Set(
      (made ?? [])
        .map((project) => project.id)
        .filter((id) => !deleting.includes(id))
    )
    const kept = (conversations ?? []).filter(
      (conversation) => !removed.includes(conversation.id)
    )
    // One whose project is gone goes to the recents. Copied only when its project changes, so other rows skip a render.
    const shown = kept.map((conversation) => {
      const placedIn =
        conversation.id in placed
          ? placed[conversation.id]
          : conversation.project
      const project = placedIn !== null && known.has(placedIn) ? placedIn : null
      return project === conversation.project
        ? conversation
        : { ...conversation, project }
    })
    const laid = sectionsOf(
      [...shown, ...left].toSorted((a, b) => b.last - a.last)
    )
    // Drop a closing copy whose conversation is still listed, so it isn't shown twice.
    const copies = new Set(left)
    const single = (items: Conversation[]) =>
      items.filter(
        (each) =>
          !copies.has(each) ||
          !items.some((other) => other.id === each.id && !copies.has(other))
      )
    const sections = {
      starred: single(laid.starred),
      projects: laid.projects.map(([id, items]): [string, Conversation[]] => [
        id,
        single(items),
      ]),
      recents: single(laid.recents),
    }
    const listed = new Set(sections.projects.map(([id]) => id))
    // Empty projects too.
    const empty = [...known]
      .filter((id) => !listed.has(id))
      .map((id): [string, Conversation[]] => [id, []])
    const standing = [...sections.projects, ...empty].filter(
      ([id]) => !closing.some(([shut]) => shut === id)
    )
    const shutting = closing.map(([id, items]): [string, Conversation[]] => [
      id,
      items,
    ])
    return { ...sections, projects: [...standing, ...shutting] }
  }, [closing, conversations, deleting, left, made, placed, removed])
  const unordered = listed.map(([id]) => id).filter((id) => !order.includes(id))
  if (unordered.length > 0)
    setOrder((list) => [
      ...unordered.filter((id) => !list.includes(id)),
      ...list,
    ])
  // Memoized by hand: the compiler doesn't keep toSorted's result, so every change to the sidebar's state made a new
  // list and rendered every row again (20-30ms).
  const projects = useMemo(
    () => listed.toSorted(([a], [b]) => order.indexOf(a) - order.indexOf(b)),
    [listed, order]
  )
  // Kept in the old place while its row closes up, for as long as a drop takes.
  const leave = (conversation: Conversation) => {
    if (reducedMotion()) return
    setLeft((list) => [
      ...list.filter((each) => each.id !== conversation.id),
      conversation,
    ])
    setTimeout(
      () => setLeft((list) => list.filter((each) => each !== conversation)),
      DROP.duration
    )
  }
  // Show it in the new place at once; the old row closes up as the new one opens.
  const shift = (conversation: Conversation, project: string | null) => {
    setPlaced((map) => ({ ...map, [conversation.id]: project }))
    leave(conversation)
  }
  // Off the list at once, closing up like a moved row, rather than when the list reloads.
  const remove = async (conversation: Conversation) => {
    setRemoved((ids) => [...ids, conversation.id])
    leave(conversation)
    if (!(await onDelete([conversation.id], null)))
      setRemoved((ids) => ids.filter((id) => id !== conversation.id))
  }
  // Off the list at once, folding shut with its conversations; if the runtime's delete fails, they come back.
  const deleteProject = async (
    project: string,
    items: Conversation[],
    loaded = true
  ) => {
    const ids = items.map((conversation) => conversation.id)
    setRemoved((list) => [...list, ...ids])
    setDeleting((list) => [...list, project])
    if (project === selectedProject) openRun(null)
    const forget = () => {
      setClosing((list) => list.filter(([id]) => id !== project))
      setOpened(project, false)
    }
    if (reducedMotion()) forget()
    else {
      setClosing((list) => [...list, [project, items, names[project] ?? ""]])
      setTimeout(forget, DROP.duration)
    }
    const deleted =
      loaded && ids.length === 0
        ? (await onDeleteProject(project)) !== null
        : await onDelete(ids, project)
    if (!deleted) {
      setRemoved((list) => list.filter((id) => !ids.includes(id)))
      setDeleting((list) => list.filter((id) => id !== project))
    }
  }
  // Undone if the move fails. A project stays when its last conversation moves out.
  const move = async (conversation: Conversation, project: string | null) => {
    const from = conversation.project
    if (from === project) return
    shift(conversation, project)
    if ((await onMove(conversation.id, project)) === null)
      shift({ ...conversation, project }, from)
  }
  // Into or out of Starred at once (App shows the new star until the lists have it); undone if the runtime refuses.
  const star = async (conversation: Conversation, starred: boolean) => {
    if (conversation.starred === starred) return
    leave(conversation)
    if (!(await onStar(conversation.id, starred)))
      leave({ ...conversation, starred })
  }
  // The new project's id, opened; null if it wasn't created.
  const createProject = async (name: string) => {
    const project = await onCreateProject(name)
    if (project === null) return null
    setOpened(project.id, true)
    return project.id
  }
  // Shown at once. The id doesn't change, so its conversations and place stay.
  const renameProject = async (project: string, name: string) => {
    setRenamed((map) => ({ ...map, [project]: name }))
    if ((await onRenameProject(project, name)) === null)
      setRenamed((map) =>
        Object.fromEntries(Object.entries(map).filter(([id]) => id !== project))
      )
  }
  return {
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
  }
}
