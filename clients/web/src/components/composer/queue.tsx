import { useEffect, useRef, useState, type CSSProperties } from "react"
import { cn } from "cn"

import { ClockIcon, TrashIcon } from "@/components/icons"
import { Button } from "@/components/ui/button"
import { useLiquidGlass } from "@/hooks/use-liquid-glass"
import { type Pending } from "@/lib/api"
import { useT } from "@/lib/i18n"
import { CARD_RADIUS as R } from "@/lib/liquid-glass"

/** Messages queued while the run works (⌘/Ctrl+Enter), on a card tucked behind the composer's top edge. When the run
 * ends, the first starts the next run. The card sinks behind the composer while it asks a question. */
export function Queue({
  messages,
  hidden,
  onWithdraw,
}: {
  messages: Pending[]
  hidden: boolean // the composer is asking a question
  onWithdraw?: (message: Pending) => void
}) {
  const t = useT()
  // Kept while the card folds away, so it does not go blank as it closes.
  const [kept, setKept] = useState(messages)
  if (messages.length > 0 && messages !== kept) setKept(messages)
  const shut = hidden || messages.length === 0
  // The card's rim bends what is under it, using the lens map cut into pieces and stretched to fit.
  const lens = useLiquidGlass()
  const card = useRef<HTMLUListElement>(null)
  const [size, setSize] = useState<{ width: number; height: number }>()
  useEffect(() => {
    const element = card.current
    if (!lens || !element) return
    const observer = new ResizeObserver(([entry]) => {
      const [box] = entry.borderBoxSize
      setSize({ width: box.inlineSize, height: box.blockSize })
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [lens])
  const bent = lens && size && size.width > 2 * R && size.height > R
  return (
    // Folds on the question row's curve, so as one appears the other goes and the conversation barely moves. Only the
    // card's foot under the composer (-mb-6, inside pb-7.5) is clipped, so it sinks into the composer.
    <div
      inert={shut}
      className={cn(
        "grid transition-[grid-template-rows] duration-300 ease-(--ease-drawer) motion-reduce:transition-none",
        shut ? "grid-rows-[0fr]" : "grid-rows-[1fr]"
      )}
    >
      <div className="-mb-6 min-h-0 overflow-hidden">
        {bent && (
          <svg aria-hidden width={0} height={0} className="absolute">
            <filter
              id="queue-lens"
              x={0}
              y={0}
              width={size.width}
              height={size.height}
              filterUnits="userSpaceOnUse"
              primitiveUnits="userSpaceOnUse"
              colorInterpolationFilters="sRGB"
            >
              {/* Grey (no shift) where no piece lies, then the corners, top and sides, each stretched to fit. */}
              <feFlood
                floodColor="rgb(128 128 128)"
                floodOpacity={0.5}
                result="flat"
              />
              <feImage
                href={lens.rim.topLeft}
                x={0}
                y={0}
                width={R}
                height={R}
                preserveAspectRatio="none"
                result="topLeft"
              />
              <feImage
                href={lens.rim.top}
                x={R}
                y={0}
                width={size.width - 2 * R}
                height={R}
                preserveAspectRatio="none"
                result="top"
              />
              <feImage
                href={lens.rim.topRight}
                x={size.width - R}
                y={0}
                width={R}
                height={R}
                preserveAspectRatio="none"
                result="topRight"
              />
              <feImage
                href={lens.rim.left}
                x={0}
                y={R}
                width={R}
                height={size.height - R}
                preserveAspectRatio="none"
                result="left"
              />
              <feImage
                href={lens.rim.right}
                x={size.width - R}
                y={R}
                width={R}
                height={size.height - R}
                preserveAspectRatio="none"
                result="right"
              />
              <feMerge result="map">
                <feMergeNode in="flat" />
                <feMergeNode in="topLeft" />
                <feMergeNode in="top" />
                <feMergeNode in="topRight" />
                <feMergeNode in="left" />
                <feMergeNode in="right" />
              </feMerge>
              <feDisplacementMap
                in="SourceGraphic"
                in2="map"
                scale={lens.scale}
                xChannelSelector="A"
                yChannelSelector="R"
              />
            </filter>
          </svg>
        )}
        {/* Whatever leaves goes first; only transform and opacity animate. Each icon sits 12px from the card's top,
          the composer and its neighbour (28px rows plus 6px at each end). The frost blurs what passes under it past
          reading (rounded-t-2xl is R). */}
        <ul
          ref={card}
          style={
            bent
              ? ({ "--glass-bend": "url(#queue-lens)" } as CSSProperties)
              : undefined
          }
          className={cn(
            "mx-3.5 rounded-t-2xl glass pt-1.5 pb-7.5 transition-[translate,opacity] ease-(--ease-drawer) [--glass-frost:3px] motion-reduce:translate-y-0 motion-reduce:delay-0 motion-reduce:[transition-duration:150ms]",
            shut
              ? "translate-y-full opacity-0 [transition-duration:300ms,150ms]"
              : "[transition-delay:100ms] [transition-duration:300ms,250ms]"
          )}
        >
          {kept.map((message) => (
            <li
              key={message.id}
              className="flex h-7 items-center gap-2.5 pr-1.5 pl-2.5 text-sm"
            >
              <ClockIcon className="size-4 shrink-0 text-muted-foreground" />
              {/* One line each, like sidebar names. */}
              <span className="min-w-0 flex-1 truncate">{message.text}</span>
              {onWithdraw && (
                <Button
                  variant="ghost"
                  size="icon-xs"
                  className="size-6 rounded-full text-muted-foreground hover:text-foreground"
                  aria-label={t.composer.withdraw}
                  onClick={() => onWithdraw(message)}
                >
                  <TrashIcon aria-hidden className="size-4" />
                </Button>
              )}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
