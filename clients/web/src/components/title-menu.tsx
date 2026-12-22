import { useState, type ReactNode, type RefObject } from "react"
import { cn } from "cn"

import { ChevronDownIcon } from "@/components/icons"
import { ConversationMenuItems } from "@/components/sidebar/conversation-item"
import type { ConversationEdits } from "@/components/sidebar/app-sidebar"
import { NameField } from "@/components/sidebar/name-field"
import { StarButton } from "@/components/star-button"
import { useRename } from "@/hooks/use-rename"
import { Button, buttonVariants } from "@/components/ui/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import type { Conversation } from "@/lib/api"
import { nameOf } from "@/lib/conversations"
import { useT } from "@/lib/i18n"
import { projectHref } from "@/lib/route"

/** The open conversation's name in the header, with its star. It opens the sidebar row's menu (none while running)
 * but renames in place. The project's name before it links back and is cut beyond a third of the space (a quarter on
 * a phone), so it can't push the conversation's name out of sight. */
export function TitleMenu({
  conversation,
  project,
  running,
  edits,
  onRename,
}: {
  conversation: Conversation
  project: string | undefined // the name of the project it is in
  running: boolean
  edits: RefObject<ConversationEdits | null>
  onRename: (id: string, title: string) => Promise<{ title: string } | null>
}) {
  const title = (
    <ConversationTitle
      conversation={conversation}
      running={running}
      edits={edits}
      onRename={onRename}
    />
  )
  if (!conversation.project || !project) return title
  return (
    <div className="flex min-w-0 flex-1 items-center gap-2">
      <a
        href={projectHref(conversation.project)}
        className={cn(
          buttonVariants({ variant: "ghost" }),
          "max-w-1/4 shrink-0 justify-start border-0 px-2 font-normal text-muted-foreground md:max-w-1/3"
        )}
      >
        <span className="truncate">{project}</span>
      </a>
      <span aria-hidden className="text-sm text-muted-foreground/40">
        /
      </span>
      {title}
    </div>
  )
}

function ConversationTitle({
  conversation,
  running,
  edits,
  onRename,
}: {
  conversation: Conversation
  running: boolean
  edits: RefObject<ConversationEdits | null>
  onRename: (id: string, title: string) => Promise<{ title: string } | null>
}): ReactNode {
  const t = useT()
  const { draft, setDraft, title, start, cancel, commit } = useRename(
    conversation,
    onRename
  )
  const name = title ?? nameOf(conversation)
  // The sidebar's edits, captured when the menu opened.
  const [menu, setMenu] = useState<ConversationEdits | null>(null)

  // As wide as the name being typed, with its text where the button's was: a hidden copy sizes the field. The button
  // has no border, so its text sits on the 16px column of the header buttons' icons.
  if (draft !== null)
    return (
      <div className="relative min-w-0 text-sm font-medium">
        <span
          aria-hidden
          className="invisible block h-9 overflow-hidden px-2 whitespace-pre"
        >
          {draft}{" "}
        </span>
        <NameField
          value={draft}
          label={t.sidebar.renameConversation}
          onChange={setDraft}
          onSave={commit}
          onCancel={cancel}
          className="absolute inset-0 rounded-lg bg-muted px-2 outline-none"
        />
      </div>
    )
  // Goes through the sidebar, so the row moves as it does from its own menu.
  const star = (
    <StarButton
      starred={conversation.starred}
      onToggle={() => edits.current?.star(conversation, !conversation.starred)}
    />
  )
  if (running)
    return (
      <div className="flex min-w-0 items-center gap-2">
        <h1 className="min-w-0 truncate px-2 text-sm font-medium">{name}</h1>
        {star}
      </div>
    )
  return (
    <div className="flex min-w-0 items-center gap-2">
      <DropdownMenu
        onOpenChange={(open) => {
          if (open) setMenu(edits.current)
        }}
      >
        <h1 className="flex min-w-0">
          <DropdownMenuTrigger
            render={
              <Button
                variant="ghost"
                className="min-w-0 shrink gap-1.5 border-0 px-2"
              />
            }
          >
            <span className="truncate">{name}</span>
            <ChevronDownIcon className="size-4 text-muted-foreground" />
          </DropdownMenuTrigger>
        </h1>
        {/* No focus back to the button (finalFocus), since the rename field takes its place. */}
        <DropdownMenuContent align="start" finalFocus={false}>
          {menu && (
            <ConversationMenuItems
              conversation={conversation}
              projects={menu.projects}
              onRename={start}
              onDelete={menu.remove}
              onMove={menu.move}
              onStar={menu.star}
              onNewProject={menu.bringIn}
            />
          )}
        </DropdownMenuContent>
      </DropdownMenu>
      {star}
    </div>
  )
}
