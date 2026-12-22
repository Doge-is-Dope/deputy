import { useLayoutEffect, useRef } from "react"
import { cn } from "cn"

import { STAR_ORIGIN, StarIcon } from "@/components/icons"
import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useT } from "@/lib/i18n"
import { EASE_OUT, EASE_SETTLE, reducedMotion } from "@/lib/motion"
// Moving from the first frame, and slowing to rest along with the size.
const TURN_EASE = "cubic-bezier(0.33, 0.15, 0.2, 1)"
const STAR_IN = 480

// Starring: the fill overshoots and settles, turning a fifth of a turn (one point) to land where the fading outline
// was. Unstarring: the fill shrinks and fades as the outline returns. Both pivot on STAR_ORIGIN, or the star drifts.
function starIn(fill: HTMLElement, outline: HTMLElement) {
  return [
    fill.animate(
      [
        { offset: 0, opacity: 0, scale: "0.5", easing: EASE_OUT },
        { offset: 0.18, opacity: 1 },
        { offset: 0.36, scale: "1.4", easing: EASE_SETTLE },
        { offset: 1, opacity: 1, scale: "1" },
      ],
      { duration: STAR_IN, fill: "backwards" }
    ),
    fill.animate([{ rotate: "0deg" }, { rotate: "72deg" }], {
      duration: STAR_IN,
      easing: TURN_EASE,
      fill: "backwards",
    }),
    outline.animate([{ opacity: 1 }, { opacity: 0 }], {
      duration: 160,
      easing: EASE_OUT,
    }),
  ]
}

function starOut(fill: HTMLElement, outline: HTMLElement) {
  return [
    fill.animate(
      [
        { opacity: 1, scale: "1" },
        { opacity: 0, scale: "0.88" },
      ],
      { duration: 180, easing: EASE_OUT }
    ),
    outline.animate([{ opacity: 0 }, { opacity: 1 }], {
      duration: 220,
      delay: 40,
      easing: EASE_OUT,
      fill: "backwards",
    }),
  ]
}

/** The open conversation's star. It animates only when pressed here or in a menu, not when a starred one opens. */
export function StarButton({
  starred,
  onToggle,
}: {
  starred: boolean
  onToggle: () => void
}) {
  const t = useT()
  const fill = useRef<HTMLSpanElement>(null)
  const outline = useRef<HTMLSpanElement>(null)
  const was = useRef(starred)
  useLayoutEffect(() => {
    if (was.current === starred) return
    was.current = starred
    if (reducedMotion() || !fill.current || !outline.current) return
    const played = (starred ? starIn : starOut)(fill.current, outline.current)
    return () => played.forEach((animation) => animation.cancel())
  }, [starred])
  // Announced as one toggle, "Star", pressed or not. The tooltip says what a press will do.
  const does = starred ? t.sidebar.unstar : t.sidebar.star
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <Button
            variant="ghost"
            size="icon"
            aria-label={t.sidebar.star}
            aria-pressed={starred}
            className="touch-target shrink-0 text-muted-foreground transition-[color,background-color,scale] duration-100 ease-(--ease-out) active:scale-90 motion-reduce:active:scale-100"
            onClick={onToggle}
          />
        }
      >
        {/* The outline with the filled star on top, each in its own wrapper so neither svg is transformed. */}
        <span className="grid *:col-start-1 *:row-start-1">
          <span ref={outline} className={cn("block", starred && "opacity-0")}>
            <StarIcon className="block size-5" />
          </span>
          <span
            ref={fill}
            className={cn("block text-star", !starred && "opacity-0")}
            style={{ transformOrigin: STAR_ORIGIN }}
          >
            <StarIcon fill="currentColor" className="block size-5" />
          </span>
        </span>
      </TooltipTrigger>
      <TooltipContent>{does}</TooltipContent>
    </Tooltip>
  )
}
