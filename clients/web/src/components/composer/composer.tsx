import {
  useEffect,
  useId,
  useImperativeHandle,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type Ref,
} from "react"
import { cn } from "cn"

import { Button } from "@/components/ui/button"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { AttachmentTiles, DropOverlay } from "@/components/attachments"
import { ComputerIcon } from "@/components/computer-icon"
import {
  AttachMenu,
  menuRowId,
  type MenuRow,
} from "@/components/composer/attach-menu"
import {
  ArrowUpIcon,
  PaperclipIcon,
  PlusIcon,
  SpinnerIcon,
  StopIcon,
} from "@/components/icons"
import { preloadMarkdown } from "@/components/markdown/markdown"
import { showError } from "@/components/notice"
import { ScreenshotViewer } from "@/components/screenshot-viewer"
import { useAttachments, useFileDrop } from "@/hooks/use-attachments"
import { editDraft, setDraft, useDraft } from "@/hooks/use-drafts"
import { NUDGE_MS } from "@/hooks/use-flash"
import { type Approval, type Decision, type Pending } from "@/lib/api"
import { PASTE_AS_FILE, type Attachment } from "@/lib/attachments"
import { useT } from "@/lib/i18n"
import { isComposing, shortcutLabel } from "@/lib/keys"
import {
  findNames,
  PICKED,
  PICKED_END,
  pieces,
  plainMentions,
} from "@/lib/mentions"
import { reducedMotion } from "@/lib/motion"
import { Kbd } from "@/components/ui/kbd"
import { QuestionRow } from "@/components/composer/question-row"
import { Queue } from "@/components/composer/queue"
import {
  AnswerPair,
  type Ask,
  useAnswerKeys,
} from "@/components/composer/answers"

/** The agent's request for the user to take over the desktop. Skipping hands control straight back. */
type Takeover = {
  text: string
  onTakeOver: () => void
  onSkip: () => void
}

// What enters the composer's corner (answers, stop, send) fades in; what it replaces goes at once.
const ANSWERS =
  "transition-opacity duration-300 ease-(--ease-drawer) motion-reduce:transition-none starting:opacity-0"

// 32px with a 4px margin, so the center stays where a 40px button's was, in line with the text and the corner.
const CORNER_BUTTON =
  "m-1 touch-target rounded-full bg-(--theme-accent) text-background duration-200 ease-(--ease-out) hover:bg-(--theme-accent)/80 motion-reduce:transition-none starting:scale-90 starting:opacity-0"

const TEXT =
  "block max-h-52 min-h-10 px-1 py-2 text-sm leading-6 whitespace-pre-wrap [scrollbar-gutter:stable]"

/** The @ mention typed before the caret. An @ inside a word, as in an email address, doesn't count. */
function typedAt(text: string, caret: number) {
  const found = /(?<![A-Za-z0-9_])@([^\s@]*)$/.exec(text.slice(0, caret))
  return found
    ? { start: found.index, end: caret, query: found[1].toLowerCase() }
    : null
}

/** A word must start with the query, or contain it in text without spaces between words (Chinese). */
function fits(words: string, query: string) {
  return words
    .toLowerCase()
    .split(/\s+/)
    .some((word) =>
      /^\w*$/.test(word) ? word.startsWith(query) : word.includes(query)
    )
}

// The menu row key for adding files.
const FILES = "files"

// In flight this long, the send button shows it is sending. Any sooner, it would flash on every send.
const SLOW_SEND_MS = 150

const ONE_LINE = 40
const SECOND_LINE = ONE_LINE + 12

/** Compose goals and steering messages, or answer approval and takeover requests. Typed text during approval becomes
 * the rejection reason; takeover replaces the input. While a run works, empty text turns send into stop. */
export function Composer({
  draftKey,
  onSubmit,
  onStop,
  running,
  blocked,
  approval = null,
  onAnswer,
  takeover = null,
  choice = null,
  queued = [],
  onWithdraw,
  computers = [],
  onComputers,
  placeholder,
  suggestion = "",
  autoFocus,
  ref,
  className,
}: {
  draftKey: string // which draft it shows (use-drafts)
  // `clear` empties the draft. It is called once the message appears, so both happen in one paint.
  // `attachments` are the files uploaded with the message.
  onSubmit: (
    goal: string,
    queue: boolean,
    clear: () => void,
    attachments: Attachment[]
  ) => Promise<unknown>
  onStop?: () => void
  running: boolean
  blocked: string | null // why a new task can't start now, if it can't
  approval?: Approval | null // the step the open run is waiting for the user to approve
  onAnswer?: (decision: Decision, note: string) => Promise<boolean> // true once answered
  takeover?: Takeover | null
  // The open question's options, used when nothing is written.
  choice?: { accept: () => Promise<boolean>; browse: () => void } | null
  queued?: Pending[] // sent to the run in progress, not read by its agents yet
  onWithdraw?: (message: Pending) => void
  // The saved computers an @ can mention, as `@name` in the text. `off` marks one that couldn't connect. `onComputers`
  // reloads them when the menu opens, so newly saved ones show.
  computers?: { id: string; name: string; off: boolean }[]
  onComputers?: () => void
  placeholder: string
  suggestion?: string // the typed answer the open question expects, shown as the placeholder. Tab or → fills it in.
  autoFocus?: boolean
  ref?: Ref<HTMLTextAreaElement>
  className?: string
}) {
  const t = useT()
  const goal = useDraft(draftKey)
  // Bound to the draft at render time, so a late send clears its own conversation's draft. Writing preloads markdown.
  const onGoalChange = (text: string) => {
    if (text.trim()) void preloadMarkdown()
    setDraft(draftKey, text)
  }
  const [sending, setSending] = useState(false)
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    if (!sending) return
    const timer = window.setTimeout(() => setSlow(true), SLOW_SEND_MS)
    return () => {
      window.clearTimeout(timer)
      setSlow(false)
    }
  }, [sending])
  const attachments = useAttachments(draftKey)
  const canSend =
    goal.trim() !== "" && !blocked && !sending && attachments.ready
  const declining = approval !== null && goal.trim() !== ""
  // Answered once; its buttons and keys stay disabled until the run moves on.
  const [answered, setAnswered] = useState<string | null>(null)
  const waiting = approval !== null && answered !== approval.id
  async function answer(decision: Decision, note = "") {
    if (!approval || !onAnswer) return false
    setAnswered(approval.id)
    const done = await onAnswer(decision, note)
    if (!done) setAnswered(null)
    return done
  }
  const textarea = useRef<HTMLTextAreaElement>(null)
  // A step waits while the agent has the desktop and a takeover while the user has it, so the two never overlap.
  const asking = !approval ? takeover : null
  // One pair of answers, given by both the buttons and the keys.
  const ask: Ask | null = approval
    ? {
        // Written text turns the primary answer into declining with that reason (also on Enter). The decline button
        // declines without the text and keeps it.
        key: "approval",
        decline: {
          label: t.composer.approval.decline,
          onClick: () => answer("reject"),
          disabled: !waiting,
        },
        accept: {
          label: (
            <span className="swap">
              <span
                data-hidden={declining ? "before" : undefined}
                aria-hidden={declining}
              >
                {t.composer.approval.approve}
              </span>
              <span
                data-hidden={declining ? undefined : ""}
                aria-hidden={!declining}
              >
                {t.composer.send}
              </span>
            </span>
          ),
          onClick: () => (declining ? submit() : answer("approve")),
          disabled: !waiting || (declining && sending),
          byEnter: !declining,
        },
      }
    : asking
      ? {
          key: "takeover",
          decline: {
            label: t.composer.takeover.skip,
            onClick: asking.onSkip,
          },
          accept: {
            label: t.liveView.takeOver,
            onClick: asking.onTakeOver,
          },
        }
      : null
  useAnswerKeys(
    ask && {
      ...(!ask.decline.disabled && { Escape: ask.decline.onClick }),
      ...(!ask.accept.disabled &&
        ask.accept.byEnter !== false && { Enter: ask.accept.onClick }),
    },
    textarea
  )
  // Files go only with a message that starts a run, which includes an answer to the main agent's question.
  const attachable = !running && !approval && !asking
  // The menu opens from plus, or while a typed @ could match a row until Esc closes it for that @. It opens even at
  // the file limit; picking more then says so (use-attachments).
  const menuId = useId()
  const [menu, setMenu] = useState(false)
  const [caret, setCaret] = useState<number | null>(null) // null unless focused with nothing selected
  const [dismissed, setDismissed] = useState<number | null>(null)
  const typed =
    caret !== null && !approval && !asking ? typedAt(goal, caret) : null
  if (dismissed !== null && dismissed !== typed?.start) setDismissed(null)
  // Deleted as the text box's own edit, so undo brings the typed @ back.
  function pickFiles() {
    const text = textarea.current
    if (!menu && typed && text) {
      text.setSelectionRange(typed.start, typed.end)
      document.execCommand("delete")
    }
    setMenu(false)
    picker.current?.click()
  }
  function mention(name: string) {
    const text = textarea.current
    if (!typed || !text) return
    text.setSelectionRange(typed.start, typed.end)
    document.execCommand("insertText", false, `${PICKED}${name}${PICKED_END}`)
  }
  function choose(row: MenuRow) {
    if (row.key === FILES) pickFiles()
    else mention(row.label)
  }
  const named: MenuRow[] =
    typed && !menu
      ? computers
          .filter((each) => fits(each.name, typed.query))
          .map(({ id, name, off }) => ({
            key: `computer-${id}`,
            label: name,
            computer: id,
            off,
          }))
      : []
  const files =
    attachable &&
    (menu || (typed !== null && fits(t.composer.attachments.add, typed.query)))
  const rows: MenuRow[] = [
    ...named,
    ...(files
      ? [
          {
            key: FILES,
            label: t.composer.attachments.add,
            icon: PaperclipIcon,
            apart: named.length > 0,
          },
        ]
      : []),
  ]
  const listed =
    rows.length > 0 && (menu || (typed !== null && dismissed !== typed.start))
  // The row Enter picks: the last chosen for this @ (or plus menu), else the first selectable.
  const listFor = menu ? -1 : (typed?.start ?? null)
  const [chosen, setChosen] = useState<{ at: number | null; key: string }>()
  const picks = rows.filter((row) => !row.off)
  const active =
    picks.find((row) => chosen?.at === listFor && row.key === chosen.key) ??
    picks[0]
  const pointAt = (key: string) => setChosen({ at: listFor, key })
  function step(by: number) {
    if (picks.length === 0) return
    const at = active ? picks.indexOf(active) : -1
    pointAt(picks[(at + by + picks.length) % picks.length].key)
  }
  // Picked computers act as one piece: shown as an icon, deleted whole, skipped by arrows, never split by a click.
  const spans = findNames(
    goal,
    computers.map((each) => each.name),
    PICKED,
    PICKED_END
  )
  const marking = spans.length > 0
  const mirror = useRef<HTMLDivElement>(null)
  // The mirror scrolls with the text box from the moment it appears, since text taller than the box may be scrolled.
  useLayoutEffect(() => {
    if (mirror.current && textarea.current)
      mirror.current.scrollTop = textarea.current.scrollTop
  }, [goal, marking])
  function keepWhole(text: HTMLTextAreaElement) {
    const at = text.selectionStart
    if (at !== text.selectionEnd) return
    const inside = spans.find((each) => at > each.start && at < each.end)
    if (inside) {
      const nearer =
        at - inside.start < inside.end - at ? inside.start : inside.end
      text.setSelectionRange(nearer, nearer)
    }
  }
  const opening = typed?.start ?? null
  useEffect(() => {
    if (opening !== null) onComputers?.()
  }, [opening, onComputers])
  // Adds dropped, picked or pasted files. A failure before upload shows a notice, as a failed upload does.
  function attach(files: File[]) {
    try {
      attachments.add(files)
    } catch (error) {
      console.error(error)
      showError(
        t.composer.attachments.failed(files.map((file) => file.name).join(", "))
      )
    }
  }
  const dragging = useFileDrop(attachable, attach)
  const picker = useRef<HTMLInputElement>(null)
  const question = approval
    ? t.composer.approval.ask(approval.consequence, approval.on)
    : asking
      ? asking.text
      : null
  // The step's screen with its target marked (middleware/approvals.py).
  const shot = approval?.screenshot
    ? { run: approval.run, name: approval.screenshot }
    : null
  const [asked, setAsked] = useState({ question, shot })
  if (question !== null && question !== asked.question)
    setAsked({ question, shot })
  const [viewing, setViewing] = useState(false)
  // The conversation follows the row's opening frame by frame (index.css).
  const [opened, setOpened] = useState(question !== null)
  const [moving, setMoving] = useState(false)
  if (opened !== (question !== null)) {
    setOpened(question !== null)
    setMoving(true)
  }
  // Past one line, or under a question, the buttons move to their own row. It stays stacked until the text is
  // emptied, so it doesn't flip back when the wider text box fits the line again.
  const [grown, setGrown] = useState(false)
  if (grown && !goal) setGrown(false)
  useLayoutEffect(() => {
    if (!grown && (textarea.current?.scrollHeight ?? 0) > SECOND_LINE)
      setGrown(true)
  }, [goal, grown])
  const stacked = grown || question !== null
  // Switching between one row and two, each part slides to its new place while the grid's height eases (FLIP).
  // Positions are measured from the grid's top, which moves with the height.
  const grid = useRef<HTMLDivElement>(null)
  const placed = useRef<{
    stacked: boolean
    height: number
    parts: Map<Element, { x: number; y: number }>
  } | null>(null)
  useLayoutEffect(() => {
    const box = grid.current
    if (!box) return
    // Offsets ignore a part's slide and the eased height, so a switch mid-switch starts from the right place.
    const parts = [...box.children].filter(
      (each): each is HTMLElement =>
        each instanceof HTMLElement && each.getClientRects().length > 0
    )
    const now = {
      stacked,
      height:
        Math.max(...parts.map((each) => each.offsetTop + each.offsetHeight)) -
        box.offsetTop +
        parseFloat(getComputedStyle(box).paddingBottom),
      parts: new Map(
        parts.map((each) => [
          each as Element,
          {
            x: each.offsetLeft - box.offsetLeft,
            y: each.offsetTop - box.offsetTop,
          },
        ])
      ),
    }
    const was = placed.current
    placed.current = now
    if (!was || was.stacked === stacked || reducedMotion()) return
    const timing = { duration: 300, easing: "cubic-bezier(0.32, 0.72, 0, 1)" }
    box.animate(
      [
        { height: `${was.height}px`, overflow: "clip" },
        { height: `${now.height}px`, overflow: "clip" },
      ],
      timing
    )
    for (const [part, to] of now.parts) {
      const from = was.parts.get(part)
      if (!from || (from.x === to.x && from.y === to.y)) continue
      part.animate(
        [
          { translate: `${from.x - to.x}px ${from.y - to.y}px` },
          { translate: "0 0" },
        ],
        timing
      )
    }
  })
  const [hint, setHint] = useState(false)
  const [stopTip, setStopTip] = useState(false)
  const hintTimer = useRef<number>(undefined)
  useEffect(() => () => window.clearTimeout(hintTimer.current), [])
  useImperativeHandle(ref, () => textarea.current!, [])

  function follow(text: HTMLTextAreaElement) {
    setCaret(
      text.selectionStart === text.selectionEnd ? text.selectionStart : null
    )
  }

  function showHint() {
    setHint(true)
    window.clearTimeout(hintTimer.current)
    hintTimer.current = window.setTimeout(() => setHint(false), NUDGE_MS)
  }

  // With `queue`, the message waits for the working run to end instead of steering it.
  async function submit(event?: FormEvent, queue = false) {
    event?.preventDefault()
    if (!canSend) return
    setSending(true)
    const sent = attachments.list
    // Removes the sent text but keeps anything written after it. A draft edited before that is left alone.
    const clear = () => {
      editDraft(draftKey, (now) =>
        now.startsWith(goal) ? now.slice(goal.length).trimStart() : now
      )
      attachments.clear(sent)
    }
    if (approval && onAnswer) {
      // Send the note as the user sees it, without the picked-computer markers.
      if (await answer("reject", plainMentions(goal).trim())) clear()
    } else {
      await onSubmit(goal.trim(), queue, clear, sent)
    }
    setSending(false)
  }

  async function takeRecommended() {
    setSending(true)
    await choice?.accept()
    setSending(false)
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (isComposing(event.nativeEvent)) return
    // Backspace or Delete removes a picked computer whole, and the arrows step over it.
    const text = event.currentTarget
    const at = text.selectionStart
    if (
      text.selectionEnd === at &&
      !event.altKey &&
      !event.ctrlKey &&
      !event.metaKey &&
      !(listed && !event.shiftKey)
    ) {
      const back = event.key === "Backspace" || event.key === "ArrowLeft"
      const piece = spans.find((each) =>
        back
          ? at > each.start && at <= each.end
          : at >= each.start && at < each.end
      )
      if (piece && (event.key === "Backspace" || event.key === "Delete")) {
        event.preventDefault()
        text.setSelectionRange(piece.start, piece.end)
        document.execCommand("delete")
        return
      }
      if (
        piece &&
        !event.shiftKey &&
        (event.key === "ArrowLeft" || event.key === "ArrowRight")
      ) {
        event.preventDefault()
        const to = back ? piece.start : piece.end
        text.setSelectionRange(to, to)
        return
      }
    }
    // With no selectable row (every computer greyed out), Enter and Tab act as usual.
    if (listed && !event.shiftKey) {
      const picking = active && (event.key === "Enter" || event.key === "Tab")
      if (picking || ["Escape", "ArrowUp", "ArrowDown"].includes(event.key))
        event.preventDefault()
      if (picking) return choose(active)
      if (event.key === "Escape")
        return menu ? setMenu(false) : setDismissed(typed?.start ?? null)
      if (event.key === "ArrowUp") return step(-1)
      if (event.key === "ArrowDown") return step(1)
    }
    // ⌘/Ctrl+Enter queues the message until the run ends. With nothing written and a step waiting, Enter is left to
    // approve the step (useAnswerKeys).
    const key = event.shiftKey ? "" : event.key
    if (
      suggestion &&
      !goal &&
      (key === "Tab" || key === "ArrowRight") &&
      !event.altKey &&
      !event.ctrlKey &&
      !event.metaKey
    ) {
      event.preventDefault()
      onGoalChange(suggestion)
      return
    }
    if (choice && !goal.trim() && key === "ArrowUp") {
      event.preventDefault()
      choice.browse()
      return
    }
    if (key !== "Enter" || (approval && !declining)) return
    event.preventDefault()
    // A held Enter's repeats may come from a press meant for something else, like image markup.
    if (event.repeat) return
    // With nothing written, Enter takes the recommended answer, unless files wait to go with the user's own answer.
    if (choice && !goal.trim() && attachments.list.length === 0) {
      if (blocked) showHint()
      else if (!sending) void takeRecommended()
      return
    }
    if (goal.trim() && blocked) showHint()
    else submit(undefined, event.metaKey || event.ctrlKey)
  }

  const stop = (
    <Tooltip
      key="stop"
      open={stopTip || hint}
      onOpenChange={(open) => {
        setStopTip(open)
        if (!open) setHint(false)
      }}
    >
      <TooltipTrigger
        render={
          <Button
            type="button"
            size="icon-sm"
            className={CORNER_BUTTON}
            aria-label={t.composer.stop}
            onClick={onStop}
          />
        }
      >
        <StopIcon className="size-5" />
      </TooltipTrigger>
      <TooltipContent>{hint ? blocked : t.composer.stop}</TooltipContent>
    </Tooltip>
  )

  return (
    <div className={cn("relative", className)}>
      {asked.shot && (
        <ScreenshotViewer
          run={asked.shot.run}
          shots={[{ name: asked.shot.name, label: asked.question ?? "" }]}
          index={viewing ? 0 : null}
          onIndexChange={(index) => setViewing(index !== null)}
        />
      )}
      {dragging && <DropOverlay />}
      <Queue
        messages={queued}
        hidden={question !== null || !!asking}
        onWithdraw={onWithdraw}
      />
      {/* Opaque in dark mode too: the muted tint is mixed in, not translucent. */}
      <form
        onSubmit={submit}
        className="relative rounded-4xl border bg-composer shadow-[0_2px_8px_rgb(0_0_0/0.04)]"
      >
        <QuestionRow
          question={question}
          asked={asked}
          moving={moving}
          onMoved={() => setMoving(false)}
          onView={() => setViewing(true)}
        />
        {/* Focus stays put, so this live region lets a screen reader announce the question as it appears. */}
        <span className="sr-only" aria-live="polite">
          {question ?? ""}
        </span>
        <label htmlFor="goal" className="sr-only">
          {t.composer.goal}
        </label>
        {listed && (
          <AttachMenu
            id={menuId}
            label={
              named.length > 0 ? t.composer.mention : t.composer.attachments.add
            }
            rows={rows}
            active={active?.key}
            onPoint={pointAt}
            onChoose={choose}
          />
        )}
        <AttachmentTiles
          draft={draftKey}
          list={attachments.list}
          onRemove={attachments.remove}
          onRetry={attachments.retry}
        />
        {/* One grid, so the text box keeps its element and focus as the buttons move. Rows keep their content height
          while the grid's height eases. */}
        <div
          ref={grid}
          className="grid grid-cols-[auto_minmax(0,1fr)_auto] content-start items-end gap-x-2 p-2"
          style={{
            gridTemplateAreas: stacked
              ? '"text text text" "plus . corner"'
              : '"plus text corner"',
          }}
        >
          {/* Opposite send, with the same size and inset. Focus stays in the text, where the menu's keys work. */}
          {attachable && (
            <Tooltip>
              <TooltipTrigger
                render={
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon-sm"
                    className="touch-target m-1 rounded-full [grid-area:plus]"
                    aria-label={t.composer.attachments.add}
                    aria-haspopup="listbox"
                    aria-expanded={listed}
                    aria-controls={listed ? menuId : undefined}
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => {
                      textarea.current?.focus()
                      setMenu(!listed)
                      if (listed) setDismissed(typed?.start ?? null)
                    }}
                  />
                }
              >
                <PlusIcon
                  className={cn(
                    "transition-transform duration-200 ease-(--ease-out) motion-reduce:transition-none",
                    listed && "rotate-45"
                  )}
                />
              </TooltipTrigger>
              <TooltipContent>
                {t.composer.attachments.add}
                <Kbd>@</Kbd>
              </TooltipContent>
            </Tooltip>
          )}
          <input
            ref={picker}
            type="file"
            multiple
            hidden
            onChange={(event) => {
              attach([...(event.target.files ?? [])])
              event.target.value = ""
            }}
          />
          {/* Hidden, not removed, during a takeover request, so the written text survives. */}
          <div
            className={cn(
              "relative min-w-0 [grid-area:text]",
              stacked && "pl-1.5",
              asking && "hidden"
            )}
          >
            <div className="relative">
              {/* A picked computer's icon replaces its @ and the space after it. It is drawn on a mirror laid out
                  exactly like the text box, whose own text turns transparent there while its caret stays. */}
              {marking && (
                <div
                  ref={mirror}
                  aria-hidden
                  className={cn(
                    TEXT,
                    "pointer-events-none absolute inset-0 overflow-hidden break-words"
                  )}
                >
                  {pieces(goal, spans).map((piece, index) =>
                    piece.name !== undefined ? (
                      <span key={index}>
                        <span className="relative">
                          <span className="invisible">{PICKED}</span>
                          <ComputerIcon
                            id={
                              computers.find((each) => each.name === piece.name)
                                ?.id ?? ""
                            }
                            className="absolute top-1/2 left-0 -translate-y-1/2"
                          />
                        </span>
                        {/* A hairline stroke, not a bolder font, whose wider letters would drift from the text box. */}
                        <span className="[-webkit-text-stroke:0.4px_currentColor]">
                          {piece.text.slice(PICKED.length)}
                        </span>
                      </span>
                    ) : (
                      piece.text
                    )
                  )}
                </div>
              )}
              <textarea
                ref={textarea}
                id="goal"
                value={goal}
                onScroll={(event) => {
                  if (mirror.current)
                    mirror.current.scrollTop = event.currentTarget.scrollTop
                }}
                onChange={(event) => {
                  setMenu(false)
                  onGoalChange(event.target.value)
                  follow(event.currentTarget)
                }}
                onSelect={(event) => {
                  keepWhole(event.currentTarget)
                  follow(event.currentTarget)
                }}
                onFocus={(event) => follow(event.currentTarget)}
                onBlur={() => {
                  setMenu(false)
                  setCaret(null)
                }}
                aria-activedescendant={
                  listed && active ? menuRowId(menuId, active.key) : undefined
                }
                onKeyDown={onKeyDown}
                // Pasted files are attached; pasted text goes in as text, or as a file when it is too long to
                // show in full.
                onPaste={(event) => {
                  if (!attachable) return
                  let pasted = [...event.clipboardData.files]
                  const text = event.clipboardData.getData("text/plain")
                  if (!pasted.length && new Blob([text]).size > PASTE_AS_FILE) {
                    pasted = [new File([text], t.composer.attachments.pasted, { type: "text/plain" })]
                  }
                  if (pasted.length === 0) return
                  event.preventDefault()
                  attach(pasted)
                }}
                placeholder={placeholder}
                autoFocus={autoFocus}
                rows={1}
                className={cn(
                  TEXT,
                  "relative field-sizing-content w-full resize-none bg-transparent outline-none placeholder:text-muted-foreground placeholder:opacity-(--send-placeholder-opacity)",
                  marking &&
                    "text-transparent caret-foreground selection:bg-foreground/15 selection:text-transparent"
                )}
              />
            </div>
          </div>
          <div className="flex shrink-0 [grid-area:corner]">
            {/* Keyed apart: one tooltip passed between the stop and send buttons would get confused. */}
            {ask ? (
              <AnswerPair
                key={ask.key}
                decline={ask.decline}
                accept={ask.accept}
                className={ANSWERS}
              />
            ) : running && !goal.trim() ? (
              stop
            ) : (
              // A disabled button gets no pointer events, so the tooltip sits on a wrapper.
              <Tooltip
                key="send"
                {...(blocked && { open: hint, onOpenChange: setHint })}
              >
                <TooltipTrigger render={<span className="flex rounded-full" />}>
                  <Button
                    type="submit"
                    size="icon-sm"
                    className={CORNER_BUTTON}
                    aria-label={
                      slow
                        ? t.composer.sending
                        : running
                          ? t.composer.send
                          : t.composer.start
                    }
                    disabled={!canSend}
                  >
                    {slow ? (
                      <SpinnerIcon className="size-5" />
                    ) : (
                      <ArrowUpIcon className="size-6" />
                    )}
                  </Button>
                </TooltipTrigger>
                <TooltipContent>
                  {blocked || (
                    <>
                      {t.composer.send}
                      <Kbd>⏎</Kbd>
                      {running && (
                        <>
                          <span className="ml-1.5">{t.composer.queue}</span>
                          <Kbd>{shortcutLabel({ key: "⏎" })}</Kbd>
                        </>
                      )}
                    </>
                  )}
                </TooltipContent>
              </Tooltip>
            )}
          </div>
        </div>
      </form>
    </div>
  )
}
