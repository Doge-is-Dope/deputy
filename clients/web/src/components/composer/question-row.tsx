import { cn } from "cn"

import { HandIcon } from "@/components/icons"
import { ScreenshotPeek } from "@/components/screenshot-viewer"
import { screenshotUrl } from "@/lib/api"
import { useT } from "@/lib/i18n"

/** The last question, kept while its row folds away so the row doesn't go blank as it closes. */
export type Asked = {
  question: string | null
  shot: { run: string; name: string } | null
}

/** The question above the composer's text, with a thumbnail of the screen the step was decided from. */
export function QuestionRow({
  question,
  asked,
  moving,
  onMoved,
  onView,
}: {
  question: string | null // null shuts the row
  asked: Asked
  moving: boolean // the row is opening or closing
  onMoved: () => void
  onView: () => void // enlarges the screenshot
}) {
  const t = useT()
  // The row opens from nothing (grid rows 0fr to 1fr) as part of the composer, which grows upward, not as a tray over
  // the conversation.
  return (
    <div
      inert={!question}
      data-moving={moving || undefined}
      onTransitionEnd={(event) => {
        if (event.target === event.currentTarget) onMoved()
      }}
      className={cn(
        "grid transition-[grid-template-rows] duration-300 ease-(--ease-drawer) motion-reduce:transition-none",
        question ? "grid-rows-[1fr]" : "grid-rows-[0fr]"
      )}
    >
      {/* Pinned to the bottom, next to the text, so the rising top edge uncovers it instead of cutting through it. */}
      <div className="flex min-h-0 flex-col justify-end overflow-hidden">
        <div
          className={cn(
            "flex shrink-0 items-center gap-2.5 pt-3.5 pr-4 pl-4.5 transition-[opacity,translate] duration-300 ease-(--ease-drawer) motion-reduce:transition-none",
            // When closing, the text fades in half the fold's time, so the shrinking row never cuts through it.
            !question &&
              "translate-y-2 opacity-0 [transition-duration:150ms,300ms]"
          )}
        >
          {/* As the conversation shows for a waiting step, lined up with the plus button's icon. */}
          <HandIcon className="size-5 shrink-0 text-warning" />
          <p className="min-w-0 py-0.5 text-sm text-pretty">{asked.question}</p>
          {asked.shot && (
            <ScreenshotPeek run={asked.shot.run} name={asked.shot.name}>
              <button
                type="button"
                onClick={() => onView()}
                aria-label={t.run.enlarge(asked.question ?? "")}
                className="ml-auto shrink-0 cursor-zoom-in rounded-lg outline-none focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                <img
                  src={screenshotUrl(asked.shot.run, asked.shot.name, 192)}
                  alt=""
                  width={48}
                  height={30}
                  className="aspect-[16/10] w-12 rounded-xs border bg-muted object-cover transition-opacity hover:opacity-85"
                />
              </button>
            </ScreenshotPeek>
          )}
        </div>
      </div>
    </div>
  )
}
