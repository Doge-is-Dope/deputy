import {
  closestCenter,
  pointerWithin,
  type Active,
  type CollisionDetection,
  type DropAnimation,
  type Modifier,
} from "@dnd-kit/core"
import { CSS, getEventCoordinates } from "@dnd-kit/utilities"
import { cn } from "cn"

import { type Conversation } from "@/lib/api"
import { FolderIcon } from "@/components/icons"
import { DROP } from "@/components/sidebar/motion"

// The dragged project (DragOverlay): a shut folder and its name, raised like a menu.
export function DraggedProject({ name }: { name: string }) {
  return (
    <div className="flex h-8 items-center gap-2.5 rounded-md bg-sidebar-accent pr-2 pl-row-icon text-sm text-sidebar-accent-foreground shadow-md ring-1 ring-foreground/10 pointer-coarse:h-10">
      <FolderIcon className="shrink-0" />
      <span className="truncate">{name}</span>
    </div>
  )
}

// A chip as wide as its name beside the pointer, so the project under it stays visible (DragOverlay).
export function DraggedConversation({
  name,
  faint,
}: {
  name: string
  faint: boolean
}) {
  return (
    <div
      className={cn(
        "flex h-8 w-max max-w-56 items-center rounded-md bg-sidebar-accent px-2.5 text-sm text-sidebar-accent-foreground shadow-md ring-1 ring-foreground/10 transition-opacity duration-150 ease-(--ease-out) motion-reduce:transition-none pointer-coarse:h-10",
        faint && "opacity-50"
      )}
    >
      <span className="truncate">{name}</span>
    </div>
  )
}

// The ring around the drop target under a dragged conversation. Inset, so a folding list doesn't clip it.
export const TAKES = "rounded-md ring-[1.5px] ring-sidebar-ring ring-inset"

const inset = (node: Element | null) =>
  node ? parseFloat(getComputedStyle(node).paddingLeft) : 0
// A chip nothing takes slides back onto the row's name and fades out as the row fades back in.
export const HOME: DropAnimation = {
  ...DROP,
  sideEffects: null,
  keyframes: ({ active, dragOverlay, transform: { initial, final } }) => [
    { transform: CSS.Transform.toString(initial), opacity: 1 },
    {
      transform: CSS.Transform.toString({
        ...final,
        x:
          final.x +
          inset(active.node) -
          inset(dragOverlay.node.firstElementChild),
      }),
      opacity: 0,
    },
  ],
}

export const carriedBy = (active: Active | null): Conversation | undefined =>
  active?.data.current?.conversation

// Drop-target ids beside the projects' own. The leading space keeps them from matching a project id.
export const RECENTS = " recents"
export const NEW_PROJECT = " new project"

// A conversation goes to whatever is under the pointer. A project swaps with the one whose bounds contain its row's
// middle, so it swaps at an open project's edge; between projects it goes to the nearest.
export const collision: CollisionDetection = (args) => {
  if (carriedBy(args.active)) return pointerWithin(args)
  const projects = args.droppableContainers.filter(
    (container) => container.id !== RECENTS && container.id !== NEW_PROJECT
  )
  if (args.collisionRect) {
    const middle = args.collisionRect.top + args.collisionRect.height / 2
    const within = projects.find((container) => {
      const rect = args.droppableRects.get(container.id)
      return rect && middle >= rect.top && middle <= rect.bottom
    })
    if (within)
      return [{ id: within.id, data: { droppableContainer: within, value: 0 } }]
  }
  return closestCenter({ ...args, droppableContainers: projects })
}

// Put a conversation's chip just below and right of the pointer.
export const byPointer: Modifier = ({
  active,
  activatorEvent,
  draggingNodeRect,
  transform,
}) => {
  const at = activatorEvent && getEventCoordinates(activatorEvent)
  if (!carriedBy(active) || !at || !draggingNodeRect) return transform
  return {
    ...transform,
    x: transform.x + at.x - draggingNodeRect.left + 12,
    y: transform.y + at.y - draggingNodeRect.top + 12,
  }
}

export const alongList: Modifier = ({
  active,
  transform,
  draggingNodeRect,
  containerNodeRect,
}) => {
  if (carriedBy(active)) return transform
  if (!draggingNodeRect || !containerNodeRect) return { ...transform, x: 0 }
  const y = Math.min(
    Math.max(transform.y, containerNodeRect.top - draggingNodeRect.top),
    containerNodeRect.bottom - draggingNodeRect.bottom
  )
  return { ...transform, x: 0, y }
}
