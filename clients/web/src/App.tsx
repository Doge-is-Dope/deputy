import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react"
import { cn } from "cn"
import { toast } from "sonner"

import {
  AppSidebar,
  type ConversationEdits,
} from "@/components/sidebar/app-sidebar"
import { TitleMenu } from "@/components/title-menu"
import { Composer } from "@/components/composer/composer"
import {
  messageOrigin,
  tileOrigins,
  type SentMessage,
} from "@/components/conversation/message-send"
import { LiveView } from "@/components/desktop/live-view"
import {
  SidePanel,
  type ComputerTabInfo,
} from "@/components/side-panel/side-panel"
import {
  RunView,
  type AskedQuestion,
  type PlanReport,
} from "@/components/conversation/run-view"
import { preloadMarkdown } from "@/components/markdown/markdown"
import { Button } from "@/components/ui/button"
import { Toaster } from "@/components/ui/sonner"
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet"
import {
  SidebarInset,
  SidebarProvider,
  SidebarTrigger,
} from "@/components/ui/sidebar"
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip"
import { useConversations, useStatus, useThreadRuns } from "@/hooks/use-api"
import { useSavedComputers } from "@/hooks/use-saved-computers"
import { useOpenProject, useOpenRun } from "@/hooks/use-route"
import { Notice, notify, showError } from "@/components/notice"
import { useAttachments } from "@/hooks/use-attachments"
import { NEW_TASK, setDraft } from "@/hooks/use-drafts"
import { useConversationActions } from "@/hooks/use-conversation-actions"
import { useSeen } from "@/hooks/use-seen"
import { useIsMobile } from "@/hooks/use-mobile"
import { usePresence } from "@/hooks/use-presence"
import { useStoredWidth } from "@/hooks/use-stored-width"
import { ResizeHandle } from "@/components/resize-handle"
import { runningOf, shownDesktop, waitingOf, waitingSession } from "@/lib/api"
import {
  conversationOf,
  nameOf,
  settledStars,
  starAnswered,
  starGiven,
  withoutStars,
  withStars,
  type Stars,
} from "@/lib/conversations"
import { ComputerNames, mentioned, plainMentions } from "@/lib/mentions"
import { connectionOf, greeting } from "@/lib/format"
import { useT } from "@/lib/i18n"
import { openProjectMemory } from "@/lib/memory"
import { reducedMotion } from "@/lib/motion"
import {
  FolderIcon,
  HandIcon,
  MemoryIcon,
  PlanIcon,
  PlugIcon,
  SidebarIcon,
  TrashIcon,
} from "@/components/icons"
import {
  COMPUTER,
  markedTile,
  selectTab,
  setPanelOpen,
  showComputer,
  shownFiles,
  shownTab,
  usePanel,
  usePanelDraft,
} from "@/lib/side-panel"

// The conversation/live view divider, drawn by the element on that side. It stops 8px short of the card's edges.
const DIVIDER =
  "after:pointer-events-none after:absolute after:inset-y-2 after:z-10 after:w-px after:bg-border"

// A precise pointer is taken to mean a keyboard (read once), so a narrow window on a computer still has Enter.
const HAS_KEYBOARD = window.matchMedia("(pointer: fine)").matches

// One id, so a later wait in another conversation replaces the banner.
const WAITING_NOTICE = "waiting"
const OFFLINE_NOTICE = "offline"
/** The greeting's time is read on mount, so it stays put while the page is open. */
function Greeting() {
  useT()
  const [since] = useState(() => new Date())
  return (
    <h2 className="mb-7 text-center text-2xl tracking-tight">
      {greeting(since)}
    </h2>
  )
}

// The narrowest stage still fits the control pill with its label (~320px in English) and room around it, so the pill
// never shrinks to just its button (live-view.tsx).
const LIVE_MIN = 384
const LIVE_MAX = 640
const MAIN_MIN = 560
// How long the deletion notice offers 還原 before the runtime erases the conversation.
const UNDO_MS = 5000

export default function App() {
  const say = useT()
  const {
    status,
    offline,
    refresh: refreshStatus,
    confirmControl,
  } = useStatus()
  // Changes when a run starts, ends or names its conversation, so new names show within a second or two without
  // reloading on every poll. Null until the runtime first answers and while it is offline; lists that failed meanwhile
  // reload once it is back.
  const listsChanged =
    offline || !status
      ? null
      : `${status.titles_revision}:${status.running.map((each) => each.run).join()}`
  const {
    conversations: loaded,
    projects,
    failed: conversationsFailed,
    refresh: refreshConversations,
    lists,
  } = useConversations(
    listsChanged,
    status?.running.map((each) => each.thread) ?? []
  )
  // The address names a conversation by its first run, or any run (from older links).
  const [opened, open] = useOpenRun()
  const project = useOpenProject() // a new conversation starts in it
  // Fetched on its own, since the lists hold only a page each and may lack it.
  const {
    thread: openedThread,
    runs: threadRuns,
    turns: threadTurns,
    logs: threadLogs,
    listed,
  } = useThreadRuns(opened, listsChanged)
  const thread = openedThread ?? opened
  const [sentMessage, setSentMessage] = useState<SentMessage | null>(null)
  if (sentMessage && sentMessage.thread !== thread) setSentMessage(null)
  const [stars, setStars] = useState<Stars>({})
  const conversations = useMemo(
    () => loaded && withStars(loaded, stars),
    [loaded, stars]
  )
  // From its own runs when the loaded pages lack it (e.g. opened from search).
  const found =
    loaded?.find((each) => each.id === thread) ??
    conversationOf(threadTurns ?? []) ??
    undefined
  const [conversation] = withStars([found], stars)
  // Undefined when neither the lists nor the open conversation's runs have it.
  const listedStar = (id: string) =>
    (
      loaded?.find((each) => each.id === id) ??
      (id === thread ? found : undefined)
    )?.starred
  const settled = settledStars(stars, listedStar)
  if (settled.length > 0) setStars((map) => withoutStars(map, settled))
  const draftKey = thread ?? NEW_TASK
  usePanelDraft(draftKey)
  // A sheet over the conversation on a phone. It starts closed; a takeover opens it on its computer.
  const panel = usePanel()
  // The live view's computer, which a takeover also uses when none is named.
  const shown = status && shownDesktop(status, panel.desktop, thread)
  // What @ can name in the composer; failed connections and computers that can't connect here are greyed out.
  const { saved: savedOrNone, reload: reloadSaved } = useSavedComputers()
  const saved = useMemo(() => savedOrNone ?? [], [savedOrNone])
  const mentionable = useMemo(
    () =>
      saved.map(({ id, name, reason }) => {
        const live = status?.desktops.find((each) => each.id === id)
        return {
          id,
          name,
          off:
            !!reason ||
            (!!live && !live.computer.connected && live.computer.final),
        }
      }),
    [saved, status]
  )
  const isMobile = useIsMobile()
  const [liveWidth, setLiveWidth] = useStoredWidth("live-view-width", 520)
  // The panel takes only what the page can spare. Cramped: the conversation can't keep its width beside the narrowest
  // panel. Only these two values are kept, not the width, so a sidebar drag re-renders only when they change.
  const area = useRef<HTMLDivElement>(null)
  const [liveMax, setLiveMax] = useState(LIVE_MAX)
  const [cramped, setCramped] = useState(false)
  useEffect(() => {
    const element = area.current
    if (!element) return
    const observer = new ResizeObserver(([entry]) => {
      const width = entry.contentRect.width
      setLiveMax(Math.max(LIVE_MIN, Math.min(LIVE_MAX, width - MAIN_MIN)))
      setCramped(width < MAIN_MIN + LIVE_MIN)
    })
    observer.observe(element)
    return () => observer.disconnect()
  }, [])
  const liveShown = Math.max(LIVE_MIN, Math.min(liveWidth, liveMax))
  // Expanded or cramped, the panel covers the conversation; cramped, it also closes as the phone's sheet does.
  const [expanded, setExpanded] = useState(false)
  const covering = expanded || cramped
  // Known from the status before the list has it, including one started from a queued message.
  const session = thread === null ? null : runningOf(status, { thread })
  const sessionRun = session?.run ?? null
  const sessionGoal = session?.goal ?? null
  const panelRuns = useMemo(
    () => [
      ...(threadRuns?.map((run) => run.id) ?? (opened ? [opened] : [])),
      ...(sessionRun ? [sessionRun] : []),
    ],
    [threadRuns, opened, sessionRun]
  )
  const panelTab = shownTab(
    panel,
    shownFiles(panel, panelRuns, draftKey),
    draftKey
  )
  const computerShown = panel.open && panelTab === COMPUTER
  // An attachment's tab covers the conversation and hides any question there, so a notice says so.
  const conversationHidden =
    panel.open && (isMobile || covering) && panelTab !== COMPUTER
  // A takeover from the composer or a notice focuses the desktop; cleared once the live view reports focus or closes.
  const [focusScreen, setFocusScreen] = useState(false)
  if (focusScreen && !computerShown) setFocusScreen(false)

  const {
    input,
    current,
    approval,
    steering,
    queued,
    asking,
    started,
    start,
    stop,
    withdraw,
    remove,
    rename,
    move,
    star,
    createProject,
    renameProject,
    deleteProject,
    setControl,
    takeOver,
    skip,
    answer,
  } = useConversationActions({
    thread,
    project,
    status,
    shown: shown?.id ?? null,
    liveOpen: computerShown,
    open,
    showLive: (focus = false, desktop?: string) => {
      showComputer(undefined, desktop)
      if (focus) setFocusScreen(true)
    },
    refreshStatus,
    confirmControl,
    refreshConversations,
  })
  // ⌘⏎ on a marked-up picture sends once the composer holds the uploaded copy, unless an upload failed or another
  // conversation is open.
  const sendDraft = useRef<string | null>(null)
  const [sendsAsked, setSendsAsked] = useState(0)
  const files = useAttachments(draftKey)
  useEffect(() => {
    if (sendDraft.current === null) return
    if (
      sendDraft.current !== draftKey ||
      files.list.some(
        (each) => each.state !== "uploading" && each.state !== "ready"
      )
    )
      sendDraft.current = null
    else if (files.ready) {
      sendDraft.current = null
      input.current?.form?.requestSubmit()
    }
  }, [input, draftKey, sendsAsked, files.list, files.ready])
  const focusComposerOnClose = useRef(false)
  useLayoutEffect(() => {
    if (panel.open || !focusComposerOnClose.current) return
    focusComposerOnClose.current = false
    input.current?.focus()
  }, [input, panel.open])
  // A just-started conversation may not be readable yet, and a run started here is added before the list has it.
  // Kept stable while the conversation is the same: a new array on every keystroke or poll redraws every turn.
  const turns = useMemo(() => {
    const runs = threadRuns?.map((run) => run.id) ?? (opened ? [opened] : [])
    const late = [
      ...(started?.thread === thread ? [started.run] : []),
      ...(sessionRun ? [sessionRun] : []),
    ]
    const missing = late.filter(
      (run, index) => !runs.includes(run) && late.indexOf(run) === index
    )
    return missing.length ? [...runs, ...missing] : runs
  }, [threadRuns, opened, started, thread, sessionRun])
  // Shown before each run's log arrives.
  const goals = useMemo(
    () =>
      new Map([
        ...(sessionRun && sessionGoal
          ? [[sessionRun, sessionGoal] as const]
          : []),
        ...(threadRuns ?? []).map((run) => [run.id, run.goal] as const),
        ...(started ? [[started.run, started.goal] as const] : []),
      ]),
    [threadRuns, started, sessionRun, sessionGoal]
  )
  // The list may show a session running before the status does.
  const going = useMemo(
    () =>
      new Set(
        (threadRuns ?? [])
          .filter((run) => run.ended === null)
          .map((run) => run.id)
      ),
    [threadRuns]
  )
  // Fresh until the list has it and it is no longer in progress; reopened later, it waits for its log.
  const fresh =
    started &&
    (runningOf(status, { run: started.run }) !== null ||
      !threadRuns?.some((run) => run.id === started.run))
      ? started.run
      : null
  const running = current !== null
  const edits = useRef<ConversationEdits>(null)
  const starConversation = async (id: string, starred: boolean) => {
    setStars((map) => starGiven(map, id, starred))
    const done = await star(id, starred)
    setStars((map) => starAnswered(map, id, starred, done))
    return done
  }
  const projectName = (id: string) =>
    projects?.find((each) => each.id === id)?.name
  // A tab shows the takeover color while the user has the computer, as a reminder to hand it back. With none
  // connected, a single tab stands for the computer.
  const computers: ComputerTabInfo[] =
    status && status.desktops.length && !offline
      ? status.desktops.map((each) => {
          const reached = connectionOf(each)
          return {
            id: each.id,
            name: each.name,
            connection: reached,
            yours: reached.connected && each.control.owner === "user",
          }
        })
      : [
          {
            id: null,
            name: say.tabs.computer,
            // A red dot while offline; none with no computer connected or before the first answer.
            connection: offline
              ? { connected: false, label: say.connection.offline }
              : null,
            yours: false,
          },
        ]
  // Only an unreachable service blocks a message; others go on while one uses a computer.
  const blocked = offline ? say.home.blockedOffline : null
  // Shown as soon as the runtime goes offline, until it answers again. Never dismissed before it was shown (see the
  // waiting notice).
  const wentOffline = useRef(false)
  useEffect(() => {
    if (offline) {
      wentOffline.current = true
      notify(
        {
          icon: <PlugIcon reaching aria-hidden className="size-5 shrink-0" />,
          text: say.connection.offlineNotice,
        },
        { id: OFFLINE_NOTICE, duration: Infinity }
      )
    } else if (wentOffline.current) toast.dismiss(OFFLINE_NOTICE)
  }, [offline, say])
  // A dot marks any run waiting for the user.
  const title = conversation && nameOf(conversation)
  const waiting = waitingOf(status)
  const someoneWaits = waiting !== null
  useEffect(() => {
    const name = title || "Computer Use"
    document.title = someoneWaits ? `● ${name}` : name
  }, [title, someoneWaits])

  // While the page is visible, the open conversation is seen up to its latest run: on open, when the run ends, and when
  // the page returns to the front.
  const { isNew, markSeen } = useSeen(conversations)
  const seenUntil = conversation
    ? (conversation.latest.ended ?? conversation.latest.started)
    : null
  useEffect(() => {
    if (!thread || seenUntil === null) return
    const mark = () => {
      if (document.visibilityState === "visible") markSeen(thread, seenUntil)
    }
    mark()
    document.addEventListener("visibilitychange", mark)
    return () => document.removeEventListener("visibilitychange", mark)
  }, [thread, seenUntil, markSeen])

  // Notify once for waits in other conversations. Dismiss on opening or when the wait ends.
  const waitingId = waiting?.id ?? null
  const waitingThread = waitingSession(status)?.thread ?? null
  const waitingFor = !waiting
    ? null
    : waiting.for === "approval"
      ? say.home.waitingApproval
      : say.run.agentAsks
  const waitingTakeover = waiting?.for === "takeover"
  const waitingDesktop = waiting?.desktop
  // A notice names its conversation; its icon says what happened. The words show only while the list lacks the
  // conversation, and screen readers always get them.
  const nameIn = useCallback(
    (thread: string) => {
      const found = conversations?.find((each) => each.id === thread)
      return found ? nameOf(found) : null
    },
    [conversations]
  )
  const announced = useRef<string | null>(null)
  useEffect(() => {
    if (!waitingId || !waitingThread || !waitingFor) {
      // A dismissal lands on the next frame, so one made on page load would remove the first status's notice (same id).
      if (announced.current !== null) toast.dismiss(WAITING_NOTICE)
      return
    }
    if (waitingThread === thread && !conversationHidden) {
      announced.current = waitingId
      toast.dismiss(WAITING_NOTICE)
      return
    }
    if (announced.current === waitingId) return
    announced.current = waitingId
    // A takeover's button opens the desktop, as the composer's 「接管」 does. A step to approve is asked in the
    // conversation, or over a live view covering it.
    notify(
      {
        icon: (
          <HandIcon
            role="img"
            aria-hidden={false}
            aria-label={waitingFor}
            className="size-5 shrink-0 text-warning"
          />
        ),
        text: nameIn(waitingThread) ?? waitingFor,
        action: waitingTakeover
          ? say.liveView.takeOver
          : say.home.openConversation,
        onAction: () => {
          // Hidden under an attachment's tab here: show the computer's tab, which asks too.
          const here = waitingThread === thread
          open(waitingThread)
          if (waitingTakeover || here)
            showComputer(waitingThread, waitingDesktop)
          if (waitingTakeover) setFocusScreen(true)
        },
      },
      { id: WAITING_NOTICE }
    )
  }, [
    waitingId,
    waitingThread,
    waitingFor,
    waitingTakeover,
    waitingDesktop,
    conversationHidden,
    thread,
    say,
    open,
    nameIn,
  ])

  // Notify once when another conversation ends; ignore runs completed before page load.
  const inProgress = status?.running
  const ran = useRef<Map<string, string> | null>(null)
  useEffect(() => {
    if (!inProgress) return
    const now = new Map(inProgress.map((each) => [each.run, each.thread]))
    const before = ran.current
    ran.current = now
    if (!before) return
    for (const [run, ended] of before) {
      if (now.has(run) || ended === thread) continue
      notify(
        {
          icon: (
            <span className="flex size-5 shrink-0 items-center justify-center">
              <span
                role="img"
                aria-label={say.home.replied}
                className="size-2 rounded-full bg-unread"
              />
            </span>
          ),
          text: nameIn(ended) ?? say.home.replied,
          action: say.home.openConversation,
          onAction: () => {
            open(ended)
            if (isMobile) setPanelOpen(false)
          },
        },
        { id: `replied-${run}` }
      )
    }
  }, [inProgress, thread, say, open, nameIn, isMobile])

  // Deletes for good once the undo notice closes; undo reopens the active conversation. A project's deletion covers
  // conversations not loaded yet. Resolves true on success.
  const deleteConversations = (ids: string[], projectId: string | null) =>
    new Promise<boolean>((resolve) => {
      const previouslyOpen =
        thread !== null &&
        (ids.includes(thread) ||
          (projectId !== null && conversation?.project === projectId))
          ? thread
          : null
      if (previouslyOpen !== null) open(null)
      let undone = false
      let settled = false
      const settle = async () => {
        if (settled) return
        settled = true
        if (undone) return resolve(false)
        if (projectId !== null)
          return resolve((await deleteProject(projectId)) !== null)
        const deleted = await Promise.all(ids.map((each) => remove(each)))
        resolve(deleted.every(Boolean))
      }
      toast.custom(
        (id) => (
          <Notice
            icon={<TrashIcon aria-hidden className="size-5 shrink-0" />}
            text={
              projectId === null
                ? say.sidebar.deleted
                : say.sidebar.deletedProject(projectName(projectId) ?? "")
            }
            action={say.sidebar.restore}
            // The close button settles immediately; Sonner also reports swipes through onDismiss.
            onDismiss={() => {
              toast.dismiss(id)
              settle()
            }}
            onAction={() => {
              undone = true
              toast.dismiss(id)
              if (previouslyOpen !== null) open(previouslyOpen)
              settle()
            }}
          />
        ),
        {
          id:
            projectId === null
              ? `deleted-${ids[0]}`
              : `deleted-project-${projectId}`,
          className: "w-full",
          duration: UNDO_MS,
          onAutoClose: settle,
          onDismiss: settle,
        }
      )
    })

  const [asked, setAsked] = useState<AskedQuestion | null>(null)
  const recommended = HAS_KEYBOARD ? (asked?.recommended ?? null) : null
  const many = HAS_KEYBOARD && asked?.multiple === true
  // The typed answer the agent expects when Enter picks no option; the empty composer offers it.
  const suggestion =
    !approval && !many && recommended === null ? (asked?.suggestion ?? "") : ""

  const takeover = asking && {
    text: say.composer.takeover.ask(asking.reason, asking.on),
    onTakeOver: takeOver,
    onSkip: skip,
  }

  const composer = (
    <Composer
      draftKey={draftKey}
      onSubmit={async (written, queue, clear, attachments) => {
        const goal = plainMentions(written)
        // A picture not yet put back (完成) would be sent unmarked, so show its tab instead.
        const marked = markedTile(attachments.map((each) => each.key))
        if (marked) {
          selectTab(marked)
          setPanelOpen(true)
          showError(say.markup.finishFirst)
          return false
        }
        void preloadMarkdown()
        const draft = input.current
        const typed = draft?.value
        const address = window.location.hash
        return start(
          goal,
          queue,
          (sent) => {
            // Animates from the draft only if the draft and conversation are unchanged and it is not queued.
            const origin =
              draft &&
              draft.value === typed &&
              window.location.hash === address &&
              !(queue && sent.message) &&
              !reducedMotion()
                ? messageOrigin(draft)
                : null
            if (origin)
              setSentMessage({
                thread: sent.thread,
                run: sent.id,
                message: sent.message ?? null,
                origin,
                tiles: tileOrigins(draft!),
              })
            clear()
          },
          attachments,
          mentioned(written, saved)
        )
      }}
      computers={mentionable}
      onComputers={reloadSaved}
      // Unread messages continue in the next run.
      onStop={stop}
      running={running}
      blocked={blocked}
      approval={approval}
      onAnswer={answer}
      takeover={takeover}
      choice={
        (recommended !== null || many) && !approval
          ? {
              accept: async () => {
                if (recommended !== null) return start(recommended)
                document
                  .querySelector<HTMLElement>("[data-question-send]")
                  ?.click()
                return true
              },
              browse: () =>
                [
                  ...document.querySelectorAll<HTMLElement>(
                    "[data-question-option]"
                  ),
                ]
                  .at(-1)
                  ?.focus(),
            }
          : null
      }
      queued={queued}
      onWithdraw={withdraw}
      // A project's home already shows its name and the greeting's question.
      placeholder={
        approval
          ? say.composer.approval.placeholder
          : many
            ? say.run.question.pressEnterMany
            : recommended !== null
              ? say.run.question.pressEnter
              : asked !== null
                ? suggestion || say.run.question.placeholder
                : thread
                  ? say.home.placeholderNext
                  : say.home.placeholderNew
      }
      suggestion={suggestion}
      autoFocus={!thread}
      ref={input}
    />
  )

  // The panel's corner button expands it over the conversation or shrinks it back. Cramped, it already covers it, so
  // shrinking closes it; on a phone the button closes the sheet.
  const corner = isMobile
    ? { onClose: () => setPanelOpen(false) }
    : cramped
      ? { expanded: true, onExpand: () => setPanelOpen(false) }
      : { expanded, onExpand: () => setExpanded((value) => !value) }
  const liveView = (
    <LiveView
      status={status}
      desktop={shown}
      offline={offline}
      onTakeover={() => setControl("user")}
      onReturn={() => setControl("agent")}
      focusScreen={focusScreen}
      onScreenFocused={() => setFocusScreen(false)}
      approval={approval}
      onAnswer={answer}
      {...corner}
      className="size-full"
    />
  )
  const sidePanel = (
    <SidePanel
      computer={liveView}
      runs={panelRuns}
      draft={draftKey}
      computers={computers}
      shownComputer={shown?.id ?? null}
      place={{
        phone: isMobile,
        corner,
        expanded: !isMobile && expanded,
        // Matches when the composer takes files (composer.tsx).
        blocked:
          approval || asking
            ? say.markup.answerFirst
            : running
              ? say.markup.busy
              : null,
        // The cursor returns to the composer, closing the panel if it covers the conversation.
        onAdded: (send) => {
          if (send) {
            sendDraft.current = draftKey
            setSendsAsked((count) => count + 1)
          }
          if (isMobile || covering) setPanelOpen(false)
          // On desktop the composer is inert until React applies the close.
          if (!isMobile && covering) focusComposerOnClose.current = true
          else input.current?.focus()
        },
      }}
    />
  )
  // As the conversation view reports it. Shown beside the conversation unless hidden, or opened over it.
  const [plan, setPlan] = useState<PlanReport>({
    has: false,
    docked: true,
    written: 0,
  })
  const [planHidden, setPlanHidden] = useState(false)
  const [planOpen, setPlanOpen] = useState(false)
  // How many new plans have been shown; each is shown once.
  const [popped, setPopped] = useState(0)
  const [planOf, setPlanOf] = useState(thread)
  if (planOf !== thread) {
    setPlanOf(thread)
    setAsked(null)
    setPlan({ ...plan, written: 0 })
    setPlanOpen(false)
    setPopped(0)
  } else if (plan.written !== popped) {
    setPopped(plan.written)
    if (plan.written) {
      if (plan.docked) setPlanHidden(false)
      else setPlanOpen(true)
    }
  }
  // Opened over the conversation, it closes once the run being read has no plan; scrolling back won't reopen it.
  if (planOpen && !plan.has) setPlanOpen(false)
  const planShown = plan.docked ? !planHidden : planOpen
  const closePlan = useCallback(() => setPlanOpen(false), [])
  // Stable, so no turn redraws; always calls the latest `start`.
  const starting = useRef(start)
  useEffect(() => {
    starting.current = start
  })
  const reply = useCallback((text: string) => starting.current(text), [])
  // A new question focuses the composer unless the user types elsewhere. Not on a phone: the keyboard would cover it.
  const questioned = asked !== null
  useEffect(() => {
    if (questioned && HAS_KEYBOARD && document.activeElement === document.body)
      input.current?.focus()
  }, [questioned, input])
  // The status shows the run ended, which changes the lists (listsChanged). Opening an ended run also ends a stream,
  // which reloads none.
  const onRunEnded = refreshStatus
  // Steering messages, shown in place by the session's turn.
  const steered = useMemo(
    () => (current === null ? null : { run: current, messages: steering }),
    [current, steering]
  )
  const showPanel = !isMobile && panel.open
  // Stays mounted while it slides out (its duration-300); reopened on the way out, it turns back from there.
  const [panelMounted, panelClosing] = usePresence(showPanel, 300)
  // Closed while expanded, it opens beside the conversation next time.
  if (!panelMounted && expanded) setExpanded(false)

  return (
    <ComputerNames.Provider value={saved}>
      <SidebarProvider>
        <AppSidebar
          conversations={conversations}
          // The list isn't requested while offline, so with none loaded it counts as failed.
          conversationsFailed={conversationsFailed || offline}
          lists={lists}
          status={status}
          offline={offline}
          openConversation={thread}
          selectedProject={project}
          isNew={isNew}
          onDelete={deleteConversations}
          onRename={rename}
          onMove={move}
          onStar={starConversation}
          projects={projects}
          onCreateProject={createProject}
          onRenameProject={renameProject}
          onDeleteProject={deleteProject}
          composer={input}
          edits={edits}
        />
        <SidebarInset className="h-svh min-w-0 overflow-hidden">
          <div ref={area} className="relative flex min-h-0 flex-1">
            {/* On a phone the sidebar sheet has no rail, so its toggle sits here, its icon on the content's 16px
            edge. */}
            {isMobile && (
              <SidebarTrigger className="touch-target absolute top-1.5 left-2 z-20" />
            )}
            {/* Keeps its width when the panel covers it, so nothing reflows. It draws the divider while covered, so
            the expanding panel sweeps over the line instead of carrying it. */}
            <div
              data-slot="live-gap"
              className={cn(
                "relative flex min-w-0 flex-1 flex-col transition-[margin-right] duration-300 ease-(--ease-panel) motion-reduce:transition-none",
                panelMounted && covering && [DIVIDER, "after:right-0"]
              )}
              style={{ marginRight: showPanel ? liveShown : 0 }}
              inert={showPanel && covering}
            >
              {/* 8px gaps plus 8px button insets put the ends 16px from the column's edges, like its content. The
              ends leave room for the sidebar's toggle (phone) and the live view's toggle. */}
              <header
                className={cn(
                  "flex h-12 shrink-0 items-center gap-2 pl-13 transition-[padding] duration-300 ease-(--ease-panel) motion-reduce:transition-none md:h-13 md:pl-2",
                  showPanel ? "pr-2" : "pr-13"
                )}
              >
                {/* Its text aligns with the header buttons' icons. */}
                {conversation && (
                  <TitleMenu
                    key={conversation.id}
                    conversation={conversation}
                    project={
                      conversation.project
                        ? projectName(conversation.project)
                        : undefined
                    }
                    running={running}
                    edits={edits}
                    onRename={rename}
                  />
                )}
                {/* Above the panel, so it fades as the panel covers it instead of being cut off. Hidden while empty,
                or the header's gap would push the title's star 8px too far from the panel's toggle. */}
                <div
                  className={cn(
                    "relative z-20 ml-auto flex items-center gap-2 transition-[opacity,filter,scale] ease-(--ease-out) empty:hidden",
                    showPanel && covering
                      ? "pointer-events-none scale-95 opacity-0 blur-[2px] duration-150 motion-reduce:scale-100 motion-reduce:blur-none"
                      : "delay-150 duration-200"
                  )}
                >
                  {/* Hides or shows the plan beside the conversation, or opens it over it where there is no room. */}
                  {thread && plan.has && (
                    <Tooltip>
                      <TooltipTrigger
                        render={
                          <Button
                            data-plan-toggle=""
                            variant={planShown ? "secondary" : "ghost"}
                            size="icon"
                            aria-label={say.run.plan}
                            aria-pressed={planShown}
                            // Grows in for a plan just written here, not after switching conversations.
                            className={cn(
                              "touch-target transition-[opacity,scale,background-color] duration-200 ease-(--ease-out)",
                              plan.written > 0 &&
                                "starting:scale-90 starting:opacity-0"
                            )}
                            onClick={() =>
                              plan.docked
                                ? setPlanHidden(!planHidden)
                                : setPlanOpen(!planOpen)
                            }
                          />
                        }
                      >
                        <PlanIcon className="size-5" />
                      </TooltipTrigger>
                      <TooltipContent>
                        {planShown ? say.home.hidePlan : say.home.showPlan}
                      </TooltipContent>
                    </Tooltip>
                  )}
                </div>
              </header>

              {thread ? (
                <RunView
                  key={thread}
                  thread={thread}
                  runs={turns}
                  logs={threadLogs}
                  goals={goals}
                  going={going}
                  started={fresh}
                  sentMessage={sentMessage}
                  listed={listed}
                  status={status}
                  asking={asking ? current : null}
                  steering={steered}
                  offline={offline}
                  composer={composer}
                  onEnded={onRunEnded}
                  onOpenLive={() => showComputer()}
                  onReply={reply}
                  onAsked={setAsked}
                  planShown={planShown}
                  onPlan={setPlan}
                  onClosePlan={closePlan}
                />
              ) : (
                <div className="flex min-h-0 flex-1 flex-col items-center justify-center overflow-y-auto px-4 pb-[10vh]">
                  {/* No suggestions on a project's home: what starts here belongs to the project. */}
                  {project ? (
                    <>
                      <h2 className="mb-3 flex items-center justify-center gap-2.5 text-center text-2xl tracking-tight">
                        <FolderIcon className="size-7 shrink-0" />
                        {projectName(project)}
                      </h2>
                      <Button
                        variant="outline"
                        className="mb-6 rounded-full text-muted-foreground"
                        onClick={() => openProjectMemory(project)}
                      >
                        <MemoryIcon data-icon="inline-start" />
                        {say.sidebar.projectMemory}
                      </Button>
                    </>
                  ) : (
                    <Greeting />
                  )}
                  <div className="w-full max-w-3xl">{composer}</div>
                  <div className="mt-5 flex max-w-3xl flex-wrap justify-center gap-2">
                    {!project &&
                      say.home.suggestions.map((suggestion) => (
                        <Button
                          key={suggestion.label}
                          variant="outline"
                          className="rounded-full text-muted-foreground"
                          onClick={() => {
                            setDraft(draftKey, suggestion.goal)
                            input.current?.focus()
                          }}
                        >
                          {suggestion.label}
                        </Button>
                      ))}
                  </div>
                </div>
              )}
            </div>

            {/* Mounted only while open or sliding out, so a closed live view stops the stream. It slides by --slide
            (index.css), which its tabs and corner button follow; reduced motion fades. It draws its own divider so
            the line slides with it; the column's edge moves on the main thread and can lag. */}
            {panelMounted && (
              <div
                data-slot="live-panel"
                inert={panelClosing}
                className={cn(
                  "@container absolute inset-y-0 right-0 z-10 translate-x-[calc(var(--slide)*100%)] bg-background transition-[width,--slide,opacity] duration-300 ease-(--ease-panel) motion-safe:animate-[reveal-panel-corner_150ms_step-end] motion-reduce:transition-opacity motion-safe:starting:[--slide:1] motion-reduce:starting:opacity-0",
                  !covering && [
                    DIVIDER,
                    "after:left-0",
                    // Hidden along the top row while less than the corner buttons' 92px shows (side-panel.tsx), so it
                    // never passes behind them: its top moves from 8px to the row's end at 52px.
                    "after:top-[calc(8px_+_clamp(0px,(92px_-_(1_-_var(--slide))_*_100cqw)_*_1000,44px))]",
                  ],
                  panelClosing &&
                    "*:opacity-0 motion-safe:[--slide:1] motion-reduce:opacity-0"
                )}
                style={{ width: covering ? "100%" : liveShown }}
              >
                {!covering && (
                  <ResizeHandle
                    from="right"
                    width={liveShown}
                    min={LIVE_MIN}
                    max={liveMax}
                    onWidth={setLiveWidth}
                    label={say.tabs.resize}
                    className="-left-1.5"
                  />
                )}
                {sidePanel}
              </div>
            )}
            {/* Stays at the window's corner above the panel, so two presses in one place open and close it. */}
            <Tooltip>
              <TooltipTrigger
                render={
                  <Button
                    variant="ghost"
                    size="icon"
                    className="touch-target absolute top-1.5 right-2 z-20 md:top-2"
                    aria-label={say.tabs.title}
                    aria-pressed={panel.open}
                    onClick={() => setPanelOpen(!panel.open)}
                  />
                }
              >
                <SidebarIcon
                  open={panel.open}
                  className="size-5 -scale-x-100"
                />
              </TooltipTrigger>
              <TooltipContent>
                {panel.open ? say.tabs.hide : say.tabs.show}
              </TooltipContent>
            </Tooltip>
          </div>
        </SidebarInset>

        {isMobile && (
          <Sheet
            open={panel.open}
            onOpenChange={(open, details) => {
              // Esc on a picture being marked up belongs to the markup; the sheet stays open and passes it on.
              const marking = panel.files.find((each) => each.key === panelTab)
              if (details.reason === "escape-key" && marking?.markup) {
                details.cancel()
                details.allowPropagation()
                return
              }
              setPanelOpen(open)
            }}
          >
            <SheetContent
              side="right"
              className="p-0 data-[side=right]:w-full data-[side=right]:sm:max-w-none"
            >
              <SheetHeader className="sr-only">
                <SheetTitle>{say.tabs.title}</SheetTitle>
                <SheetDescription>{say.tabs.description}</SheetDescription>
              </SheetHeader>
              {sidePanel}
            </SheetContent>
          </Sheet>
        )}
        {/* Centered in the viewport, ignoring the sidebar and live view. */}
        <Toaster
          position="bottom-center"
          offset={{ top: 24 }}
          mobileOffset={{ top: 64 }}
        />
      </SidebarProvider>
    </ComputerNames.Provider>
  )
}
