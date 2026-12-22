import { useEffect, useMemo, useRef, useState } from "react"
import { flushSync } from "react-dom"

import { showError } from "@/components/notice"
import {
  ApiError,
  api,
  approvalFor,
  runningOf,
  sessionOf,
  type Waiting,
  waitingsOf,
  type Decision,
  type DesktopStatus,
  type Owner,
  type Pending,
  type Started,
  type Status,
} from "@/lib/api"
import { sentWith, type Attachment } from "@/lib/attachments"
import { currentChoices } from "@/lib/choices"
import { t, useT } from "@/lib/i18n"

// A 404's message depends on the action; the default fits continuing a conversation.
function explain(error: unknown, missing = t().home.cantContinue): string {
  if (error instanceof ApiError && error.status === 409)
    return error.reason === "conversation"
      ? t().home.conversationBusy
      : t().home.busy
  if (error instanceof ApiError && error.status === 404) return missing
  if (error instanceof ApiError) return error.message
  return t().home.offline
}

/** Conversation operations and their transient state. */
export function useConversationActions({
  thread,
  project,
  status,
  shown,
  liveOpen,
  open,
  showLive,
  refreshStatus,
  confirmControl,
  refreshConversations,
}: {
  thread: string | null
  project: string | null // a new conversation starts in it
  status: Status | null
  shown: string | null
  liveOpen: boolean
  open: (thread: string | null) => void
  showLive: (focus?: boolean, desktop?: string) => void
  refreshStatus: () => void
  confirmControl: (desktop: string, control: DesktopStatus["control"]) => void
  refreshConversations: () => Promise<void>
}) {
  const say = useT()
  const input = useRef<HTMLTextAreaElement>(null)
  const working = thread === null ? null : runningOf(status, { thread })
  const current = working?.run ?? null
  // The step awaiting approval in any of the session's logs, the turn's or a task's.
  const approval = approvalFor(
    status,
    working
      ? [working.run, ...(working.turn ? [working.turn] : []), ...working.tasks]
      : []
  )

  // The run last started here, shown before its log or the list has it.
  const [started, setStarted] = useState<{
    run: string
    thread: string
    goal: string
  } | null>(null)

  // Shown at once. A queued message is kept until the status lists it or its run ends; a steering one until its run
  // ends, since the log has it a moment after the status says it was read (RunThread).
  const [justSent, setJustSent] = useState<
    { run: string; message: Pending; queued: boolean }[]
  >([])
  const listed = new Set(
    status?.running.flatMap((each) =>
      (each.queued ?? []).map((message) => message.id)
    )
  )
  const stillShown = (each: {
    run: string
    message: Pending
    queued: boolean
  }) =>
    !(each.queued && listed.has(each.message.id)) &&
    runningOf(status, { run: each.run }) !== null
  if (status && !justSent.every(stillShown))
    setJustSent(justSent.filter(stillShown))
  // Steering (shown in place) and queued (shown by the composer). Kept while unchanged, so no redraw per keystroke.
  const shownSteering = working?.pending
  const shownQueued = working?.queued
  const steering = useMemo(() => {
    const waiting = shownSteering ?? []
    const sent = justSent
      .filter((each) => each.run === current && !each.queued)
      .map((each) => each.message)
    return [
      ...waiting,
      ...sent.filter(
        (message) => !waiting.some((each) => each.id === message.id)
      ),
    ]
  }, [shownSteering, justSent, current])
  const queued = useMemo(
    () => [
      ...(shownQueued ?? []),
      ...justSent
        .filter((each) => each.run === current && each.queued)
        .map((each) => each.message),
    ],
    [shownQueued, justSent, current]
  )

  /**
   * Null on failure. Shows errors unless `ignore` matches; `missing` is the 404 message. Always refreshes the status,
   * whose revision refreshes the lists; `conversations` refreshes them directly for project writes.
   */
  async function act<T>(
    action: () => Promise<T>,
    {
      missing,
      ignore,
      conversations = false,
    }: {
      missing?: string
      ignore?: (error: unknown) => boolean
      conversations?: boolean
    } = {}
  ): Promise<T | null> {
    let result: T | null = null
    try {
      result = await action()
    } catch (error) {
      if (!ignore?.(error)) showError(explain(error, missing))
    }
    refreshStatus()
    if (conversations) refreshConversations()
    return result
  }

  // A new conversation gets a new composer; focus follows it after sending.
  const refocus = useRef<string | null>(null)
  useEffect(() => {
    if (refocus.current === null || refocus.current !== thread) return
    refocus.current = null
    input.current?.focus()
  }, [thread])

  // `queue`: wait for the session to end instead of steering it. `computers`: saved computers named, by id.
  async function start(
    goal: string,
    queue = false,
    onAccepted?: (sent: Started) => void,
    attachments: Attachment[] = [],
    computers: string[] = []
  ) {
    const queued = current !== null && queue
    const sent = await act(() =>
      api.start({
        goal,
        choices: currentChoices(),
        thread,
        project,
        queue: queued,
        attachments: attachments.flatMap((each) => (each.id ? [each.id] : [])),
        computers,
      })
    )
    if (!sent) return false
    const message = sent.message
    // Files go only with a run's opening message and show at once, like its text.
    if (!message) sentWith(sent.id, attachments)
    // The draft clearing and the new bubble show in the same paint.
    flushSync(() => {
      onAccepted?.(sent)
      if (message) {
        setJustSent((list) => [
          ...list,
          { run: sent.id, message: { id: message, text: goal }, queued },
        ])
      } else {
        setStarted({ run: sent.id, thread: sent.thread, goal })
        if (sent.thread !== thread) refocus.current = sent.thread
        open(sent.thread)
      }
    })
    return true
  }

  function stop() {
    if (current && thread) return act(() => api.stop(thread))
  }

  // A queued message that already started the next session gives a 409 that is no news.
  async function withdraw(message: Pending) {
    if (current === null) return
    await act(() => api.withdraw(current, message.id), {
      ignore: (error) => error instanceof ApiError && error.status === 409,
    })
    setJustSent((list) => list.filter((each) => each.message.id !== message.id))
  }

  // On false the sidebar brings the row back.
  async function remove(conversation: string) {
    const deleted = await act(() => api.deleteConversation(conversation), {
      missing: say.home.deleted,
    })
    if (deleted && conversation === thread) open(null)
    return deleted !== null
  }

  function rename(conversation: string, title: string) {
    return act(() => api.renameConversation(conversation, title), {
      missing: say.home.deleted,
    })
  }

  function move(conversation: string, project: string | null) {
    return act(() => api.moveConversation(conversation, project), {
      missing: say.home.deleted,
    })
  }

  async function star(conversation: string, starred: boolean) {
    const done = await act(() => api.starConversation(conversation, starred), {
      missing: say.home.deleted,
    })
    return done !== null
  }

  // Each returns the project, or null on failure.
  async function createProject(name: string) {
    const project = await act(() => api.createProject(name))
    await refreshConversations() // so it is listed before a conversation goes into it
    return project
  }

  function renameProject(project: string, name: string) {
    return act(() => api.renameProject(project, name), {
      conversations: true,
    })
  }

  function deleteProject(project: string) {
    return act(() => api.deleteProject(project), { conversations: true })
  }

  // The live view shows control failures itself; only skipping a takeover reports one in a notice.
  async function setControl(owner: Owner, desktop = shown) {
    if (desktop === null) return false
    if (owner === "user") showLive(false, desktop)
    try {
      confirmControl(desktop, await api.control(desktop, owner))
      return true
    } catch {
      refreshStatus()
      return false
    }
  }

  // Matched by any of the session's logs, since a task asks from its own; another computer may be waiting first.
  const asked =
    waitingsOf(status).find(
      (each): each is Extract<Waiting, { for: "takeover" }> =>
        each.for === "takeover" && sessionOf(status, each.run)?.run === current
    ) ?? null
  const [taken, setTaken] = useState<string | null>(null)
  // The request counts as seen once the live view shows the computer that asks.
  if (asked && liveOpen && shown === asked.desktop && taken !== asked.id)
    setTaken(asked.id)
  const asking = asked !== null && taken !== asked.id ? asked : null
  function takeOver() {
    showLive(true, asked?.desktop)
  }
  async function skip() {
    if (!asked || !(await setControl("agent", asked.desktop)))
      showError(say.composer.takeover.skipFailed)
  }

  // A step answered elsewhere just disappears on refresh; the conflict is no error.
  async function answer(decision: Decision, note: string) {
    if (!approval) return false
    const { id, desktop } = approval
    const done = await act(
      () => api.approval(desktop, id, decision, note).then(() => true),
      {
        ignore: (error) => error instanceof ApiError && error.status === 409,
      }
    )
    return done !== null
  }

  return {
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
  }
}
