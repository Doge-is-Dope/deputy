import {
  useEffect,
  useEffectEvent,
  type ComponentProps,
  type ReactNode,
  type RefObject,
} from "react"
import { cn } from "cn"

import { Button } from "@/components/ui/button"
import { Kbd } from "@/components/ui/kbd"
import { isComposing } from "@/lib/keys"

/** Enter and Esc answer the composer's question while focus is in its text or on nothing, so focus can stay put.
 * Anything else with focus keeps its keys (「拒絕」, links, the live view, the @ list, image markup, input methods), as
 * does Enter that sends a written message. A held key answers nothing. */
export function useAnswerKeys(
  keys: Partial<Record<"Enter" | "Escape", () => void>> | null,
  text: RefObject<HTMLTextAreaElement | null>
) {
  const onKeyDown = useEffectEvent((event: globalThis.KeyboardEvent) => {
    if (event.defaultPrevented || isComposing(event)) return
    if (event.shiftKey || event.ctrlKey || event.altKey || event.metaKey) return
    if (event.target !== document.body && event.target !== text.current) return
    const answer = keys?.[event.key as "Enter" | "Escape"]
    if (!answer) return
    event.preventDefault()
    if (!event.repeat) answer()
  })
  const on = keys !== null
  useEffect(() => {
    if (!on) return
    window.addEventListener("keydown", onKeyDown)
    return () => window.removeEventListener("keydown", onKeyDown)
  }, [on])
}

type AnswerChoice = {
  label: ReactNode
  onClick: () => void
  disabled?: boolean
}

/** A question's two answers. `byEnter` is false while Enter does something else (sending a written message). */
export type Ask = {
  key: string
  decline: AnswerChoice
  accept: AnswerChoice & { byEnter?: boolean }
}

export function AnswerPair({
  decline,
  accept,
  className,
}: {
  decline: AnswerChoice
  accept: AnswerChoice
  className?: string
}) {
  return (
    <div className={cn("flex gap-1.5", className)}>
      <Answer
        shortcut="Esc"
        disabled={decline.disabled}
        onClick={decline.onClick}
      >
        {decline.label}
      </Answer>
      <Answer
        primary
        shortcut="⏎"
        disabled={accept.disabled}
        onClick={accept.onClick}
      >
        {accept.label}
      </Answer>
    </div>
  )
}

/** As tall as the composer's send button plus its margin. The key hint is hidden on touch screens. */
function Answer({
  primary = false,
  shortcut,
  children,
  ...props
}: ComponentProps<typeof Button> & { primary?: boolean; shortcut?: string }) {
  return (
    <Button
      type="button"
      variant={primary ? "default" : "ghost"}
      size="lg"
      className="rounded-full font-normal"
      {...props}
    >
      {children}
      {shortcut && (
        <Kbd
          className={cn(
            "pointer-coarse:hidden",
            primary
              ? "bg-primary-foreground/15 text-primary-foreground/80"
              : "bg-foreground/[0.06]"
          )}
        >
          {shortcut}
        </Kbd>
      )}
    </Button>
  )
}
