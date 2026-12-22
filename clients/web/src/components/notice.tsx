import type { ReactNode } from "react"
import { toast, type ExternalToast } from "sonner"

import { CloseIcon, WarningIcon } from "@/components/icons"
import { Button } from "@/components/ui/button"
import { useT } from "@/lib/i18n"

/** A notice at the top of the window, rendered with toast.custom: what happened, with its icon, and an optional
    follow-up action. Equal-width surfaces keep the collapsed stack legible. */
export function Notice({
  icon,
  text,
  action,
  onAction,
  onDismiss,
}: {
  icon?: ReactNode
  text: string
  action?: string
  onAction?: () => void
  onDismiss: () => void
}) {
  const say = useT()
  return (
    <div
      data-notice
      className="flex w-full items-center rounded-3xl border bg-popover py-1.5 pr-1.5 pl-3 text-sm text-popover-foreground shadow-[0_4px_16px_rgb(0_0_0/0.08)]"
    >
      <div
        data-notice-content
        className="flex min-w-0 flex-1 items-center gap-2.5"
      >
        {icon}
        {/* Wraps so the whole message reads. One line keeps the pill shape: the 24px radius clamps to half of 44px. */}
        <span className="my-1.5 line-clamp-3 min-w-0 flex-1 break-words">
          {text}
        </span>
        <div className="flex shrink-0 items-center gap-1.5">
          {action && (
            <Button
              size="sm"
              className="shrink-0 rounded-full px-3.5"
              onClick={onAction}
            >
              {action}
            </Button>
          )}
          <Button
            variant="ghost"
            size="icon-sm"
            className="rounded-full text-muted-foreground hover:text-foreground"
            aria-label={say.common.close}
            onClick={onDismiss}
          >
            <CloseIcon aria-hidden className="size-4" />
          </Button>
        </div>
      </div>
    </div>
  )
}

/** Shows a notice. One with the same `id` replaces the previous one. Its action and close button both dismiss it. */
export function notify(
  notice: {
    icon: ReactNode
    text: string
    action?: string
    onAction?: () => void
  },
  options: ExternalToast = {}
) {
  const { onAction, ...shown } = notice
  toast.custom(
    (id) => (
      <Notice
        {...shown}
        onDismiss={() => toast.dismiss(id)}
        onAction={
          onAction &&
          (() => {
            toast.dismiss(id)
            onAction()
          })
        }
      />
    ),
    { className: "w-full", ...options }
  )
}

/** Shows why the user's request failed, as a notice. Only one shows at a time; a new one replaces it. */
export function showError(text: string) {
  notify(
    {
      icon: (
        <WarningIcon aria-hidden className="size-5 shrink-0 text-destructive" />
      ),
      text,
    },
    { id: "error" }
  )
}
