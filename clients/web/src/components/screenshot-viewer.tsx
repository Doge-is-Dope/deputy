import { useState, type ReactElement } from "react"
import { Dialog as DialogPrimitive } from "@base-ui/react/dialog"
import { PreviewCard } from "@base-ui/react/preview-card"
import { cn } from "cn"

import { Button } from "@/components/ui/button"
import { Dialog, DialogOverlay, DialogPortal } from "@/components/ui/dialog"
import { screenshotUrl } from "@/lib/api"
import type { Shot } from "@/lib/thread"
import {
  ChevronLeftIcon,
  ChevronRightIcon,
  CloseIcon,
} from "@/components/icons"
import { useT } from "@/lib/i18n"

// How long the pointer rests on a thumbnail before the preview shows, in milliseconds.
const PEEK_DELAY = 400

// The round buttons over the backdrop, and over the picture's edge on narrow screens: solid and light in both themes.
// A button with nowhere to go is hidden.
const ROUND =
  "rounded-full bg-white/90 text-black hover:bg-white hover:text-black dark:hover:bg-white disabled:invisible"

/** A thumbnail with a larger preview above it while hovered. `children` is its button, which opens it full size. */
export function ScreenshotPeek({
  run,
  name,
  children,
}: {
  run: string
  name: string
  children: ReactElement
}) {
  // A click closes it as it opens the viewer on top. Only hovering opens it, so the focus the viewer gives back as it
  // closes doesn't bring it up again.
  const [open, setOpen] = useState(false)
  return (
    <PreviewCard.Root
      open={open}
      onOpenChange={(next, { reason }) => {
        if (!next || reason === "trigger-hover") setOpen(next)
      }}
    >
      <PreviewCard.Trigger
        render={children}
        delay={PEEK_DELAY}
        onClick={() => setOpen(false)}
      />
      <PreviewCard.Portal>
        <PreviewCard.Positioner
          side="top"
          align="end"
          sideOffset={8}
          className="isolate z-50"
        >
          <PreviewCard.Popup className="origin-(--transform-origin) overflow-hidden rounded-xl bg-muted shadow-lg ring-1 ring-foreground/10 duration-150 ease-(--ease-out) data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 motion-reduce:data-open:zoom-in-100 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95 motion-reduce:data-closed:zoom-out-100">
            {/* The full screenshot, not a smaller copy: one image fetched on demand, so the viewer opens it loaded. */}
            <img
              src={screenshotUrl(run, name)}
              alt=""
              width={320}
              height={200}
              decoding="async"
              className="block aspect-[16/10] w-80 object-cover"
            />
          </PreviewCard.Popup>
        </PreviewCard.Positioner>
      </PreviewCard.Portal>
    </PreviewCard.Root>
  )
}

/**
 * A run's screenshots full screen, one at a time: arrow keys step, Escape or a click beside closes. A picture that
 * isn't a run's file gives its own URL (`src`).
 */
export function ScreenshotViewer({
  run,
  shots,
  index,
  onIndexChange,
}: {
  run?: string
  shots: (Pick<Shot, "name" | "label"> & { src?: string })[]
  index: number | null
  onIndexChange: (index: number | null) => void
}) {
  const t = useT()
  // The last screenshot shown, kept while the viewer fades out.
  const [shown, setShown] = useState(index)
  if (index !== null && index !== shown) setShown(index)
  const shot = shown === null ? null : shots[shown]
  const go = (step: number) => {
    if (index === null) return
    const next = index + step
    if (next >= 0 && next < shots.length) onIndexChange(next)
  }
  const many = shots.length > 1

  return (
    <Dialog
      open={index !== null}
      onOpenChange={(open) => !open && onIndexChange(null)}
    >
      <DialogPortal>
        <DialogOverlay className="bg-black/80 supports-backdrop-filter:backdrop-blur-none" />
        <DialogPrimitive.Popup
          onKeyDown={(event) => {
            if (event.key === "ArrowLeft") go(-1)
            if (event.key === "ArrowRight") go(1)
          }}
          onClick={(event) => {
            if (event.target === event.currentTarget) onIndexChange(null)
          }}
          className="fixed inset-0 z-50 grid place-items-center duration-200 ease-(--ease-out) outline-none data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 motion-reduce:data-open:zoom-in-100 data-closed:animate-out data-closed:duration-150 data-closed:fade-out-0 data-closed:zoom-out-95 motion-reduce:data-closed:zoom-out-100"
        >
          {shot && shown !== null && (
            <>
              <img
                src={shot.src ?? screenshotUrl(run!, shot.name)}
                alt={shot.label}
                className="max-h-[calc(100dvh-7rem)] max-w-[calc(100vw-2rem)] rounded-lg bg-muted shadow-2xl sm:max-w-[calc(100vw-9rem)]"
              />
              <div className="pointer-events-none absolute inset-x-0 bottom-0 flex items-center gap-2 px-4 pb-4 text-sm text-white">
                {/* The position (n / total) comes first, so truncating a long name never cuts it off. */}
                {many && (
                  <DialogPrimitive.Description className="shrink-0 text-white/60 tabular-nums">
                    {shown + 1} / {shots.length}
                  </DialogPrimitive.Description>
                )}
                <DialogPrimitive.Title className="min-w-0 truncate">
                  {shot.label}
                </DialogPrimitive.Title>
              </div>
              {many && (
                <>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t.screenshots.previous}
                    disabled={shown === 0}
                    onClick={() => go(-1)}
                    className={cn(ROUND, "absolute top-1/2 left-4 -mt-4.5")}
                  >
                    <ChevronLeftIcon />
                  </Button>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t.screenshots.next}
                    disabled={shown === shots.length - 1}
                    onClick={() => go(1)}
                    className={cn(ROUND, "absolute top-1/2 right-4 -mt-4.5")}
                  >
                    <ChevronRightIcon />
                  </Button>
                </>
              )}
              <DialogPrimitive.Close
                render={
                  <Button
                    variant="ghost"
                    size="icon"
                    className={cn(ROUND, "absolute top-4 right-4")}
                  />
                }
              >
                <CloseIcon />
                <span className="sr-only">{t.common.close}</span>
              </DialogPrimitive.Close>
            </>
          )}
        </DialogPrimitive.Popup>
      </DialogPortal>
    </Dialog>
  )
}
