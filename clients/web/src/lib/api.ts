// The runtime's HTTP API (runtime/src/computer_use/server.py) and the events a run writes to its log.

import { answered } from "@/lib/session"

export type Owner = "agent" | "user"
// How a log ended: a turn's ("replied", "cancelled", "error"), or a task's ("ended", "stopped", "error").
type StopReason = "replied" | "cancelled" | "error" | "ended" | "stopped"
// Why a run failed (agent/failures.py). The page shows it in words (run.errors); the code is only in copied reports.
export type ErrorCode =
  | "E-DESKTOP"
  | "E-MODEL-KEY"
  | "E-MODEL-LIMIT"
  | "E-MODEL-DOWN"
  | "E-MODEL-REQUEST"
  | "E-CALL-LIMIT"
  | "E-UNKNOWN"

/** An agent's model ("provider:model") and reasoning effort. */
export type Choice = { model: string; effort: string }

/** `learn`: whether the main agent learns rules from the user's interventions. `use`: whether runs get saved rules. */
export type MemoryChoice = { learn: boolean; use: boolean }
export type RunChoices = {
  /** Overrides by agent; an omitted field takes the runtime default. */
  agents: Record<string, Partial<Choice>>
  approvals: Approvals
  memory: MemoryChoice
  /** Whether the desktop agent may run commands on Windows, where the runtime has a host for them. */
  commands: boolean
}

type RunMessage = {
  goal: string
  choices: RunChoices
  thread?: string | null
  project?: string | null
  queue?: boolean
  attachments?: string[]
  computers?: string[]
}

export type ModelUnavailable = "no_api_key"

export type Status = {
  // Runtime defaults by agent, "main" first; "follow" means the main agent's. Overrides live in this browser
  // (lib/choices.ts) because the runtime is shared and stores no user choices.
  defaults: Record<string, Choice>
  title_model: Choice // runtime-managed, displayed read-only
  models: {
    id: string
    name: string
    efforts: string[]
    unavailable: ModelUnavailable | null
  }[]
  titles_revision: number // changes whenever a conversation gets a name (agent/title.py)
  running: Running[] // one per conversation at most
  error: { run: string; message: string } | null
  // Where the coding agent's commands run; null means no runner and so no coding agent.
  code_runner: { connected: boolean; detail: string } | null
  ice_servers: RTCIceServer[] // for the live view; a TURN server when the runtime runs in Docker
  desktops: DesktopStatus[]
  local_computers: boolean // whether the user may create a Linux computer here
}

/** A connected computer as /api/status lists it. */
export type DesktopStatus = {
  id: string
  name: string
  os: "windows" | "linux"
  // `final`: waiting won't fix it soon (a refused sign-in, no answer)
  // `reason`: a code for why it is not connected, or "" (ComputerReason)
  computer: {
    connected: boolean
    detail: string
    final: boolean
    reason: ComputerReason | ""
  }
  control: { owner: Owner; since: number; reason: string }
  active: string | null // the log of the task using it
  approval: Approval | null
  /** Commands on the Windows machine itself; null when no host is set. */
  windows_tools: { connected: boolean; detail: string } | null
}

/** Why a computer is not connected, or was not saved or started (computers/__init__.py). The page words each one. */
export type ComputerReason =
  | "unreachable"
  | "sign_in_refused"
  | "certificate_changed"
  | "no_secret_key"
  | "no_password"
  | "name_taken"
  | "launcher_off"
  | "user_limit"
  | "host_full"
  | "start_failed"

/** A computer the user saved (storage/desktops.py): one reached over Remote Desktop, or a Linux one this runtime
 * starts (local). Its secrets are never returned, only whether it has them. */
export type SavedComputer = {
  id: string
  name: string
  kind: "rdp" | "local"
  address: string // rdp only
  os: "windows" | "linux"
  username: string
  domain: string
  tools_address: string // the saved Windows Tools URL's host:port, without its token; "" if none or saved before
  has_password: boolean
  has_tools: boolean
  reason: ComputerReason | "" // why it can't connect here now
}

/** The fields sent to save a computer. A secret left out is kept, and an empty one is removed. The runtime gives a
 * remote computer Windows and a local one Linux. */
export type ComputerFields = Pick<
  SavedComputer,
  "name" | "kind" | "address" | "username" | "domain"
> & {
  password?: string
  tools_url?: string
}

/** The connected computer one of these logs is using, or null. */
export const desktopFor = (
  status: { desktops: readonly DesktopStatus[] } | null,
  logs: readonly string[]
): DesktopStatus | null =>
  status?.desktops.find(
    (each) => each.active !== null && logs.includes(each.active)
  ) ?? null

/** The shown computer: the picked tab if connected, else the one `thread`'s session uses, else the first. */
export function shownDesktop(
  status: Status,
  chosen: string | null,
  thread: string | null
): DesktopStatus | null {
  const picked = status.desktops.find((each) => each.id === chosen)
  if (picked) return picked
  const session = thread === null ? null : runningOf(status, { thread })
  const logs = session
    ? [session.run, ...(session.turn ? [session.turn] : []), ...session.tasks]
    : []
  return desktopFor(status, logs) ?? status.desktops[0] ?? null
}

const onDesktop = (desktop: string, path: string) =>
  `/api/desktops/${desktop}/${path}`

/** A session in progress (agent/session.py): a message, the main agent's turns and their tasks, until all end. */
export type Running = {
  run: string // its first turn's log, whose id is also the session's
  thread: string
  goal: string // its first message, for pages that didn't send it
  turn: string | null // the main agent's current turn's log, if any
  tasks: string[]
  pending: Pending[] // steering messages its agents haven't read yet
  queued: Pending[] // messages that start the next session once it ends
  read: string[] // ids of messages its agents have read
}
export type Pending = { id: string; text: string }

/** A step the computer-use agent asks the user to approve before it is sent (middleware/approvals.py). */
export type Approval = {
  id: string // the tool call's id, so an answer applies only to this step
  run: string
  tool: string
  consequence: string // what the step will do, in the agent's words
  screenshot: string | null // the screen it decided from, with its target marked
  since: number
  decision: Decision | null
  on?: string | null // its computer's name while several are connected (approvalFor)
}
export type Decision = "approve" | "reject"
// "ask": the user approves every flagged step. "auto": auto review first passes steps it judges not high risk and
// covered by the request (agent/review.py).
export type Approvals = "ask" | "auto"
// How a step awaiting approval was answered, as logged.
export type Outcome = "approved" | "declined" | "took_control"

export type RunSummary = {
  id: string
  thread: string // the conversation: its first run's id
  kind: "turn" | "task" // a main-agent turn, or a task it handed over
  session: string // its session: the first turn's id
  parent: string | null // for a task, the turn that handed it over
  goal: string // a turn's user message ("" when a task's end started the turn), or a task's brief
  title: string | null // the conversation's name (agent/title.py); null until named
  started: number
  actions: number // on the desktop
  ended: number | null // null while it runs, or if it never ended (the runtime stopped mid-run)
  failed: boolean // ended in an error, not a reply or a stop
  project: string | null // its conversation's project; null for none
  starred: boolean // on a first turn: whether its conversation is starred
}

/** A project of the viewer's that groups conversations. Its id stays the same when it is renamed. */
export type Project = {
  id: string
  name: string
  created: number
}

/** A conversation as the runtime lists it, with its runs folded into one (storage.Conversation). */
export type Conversation = {
  id: string // the thread: its first run's id
  project: string | null // null for none
  starred: boolean // listed under Starred; it stays in its project but leaves Recents
  title: string | null // null until the runtime names it (agent/title.py)
  goal: string // its first message, shown until it has a title
  last: number // when its latest run started; orders the lists
  latest: RunSummary
}

/** A page of a list. `next` is where the next page starts, or null on the last page. */
export type Page<T> = { items: T[]; next: string | null }
/** The most the runtime gives in one page. */
export const MAX_PAGE = 100
/** How many of a project's conversations the sidebar lists at a time. */
export const PROJECT_PAGE = 5
/** Delays between failed API reads; the last delay repeats. */
export const RETRY_MS = [500, 1000, 2000, 4000, 8000]

/** Stable runtime note codes; the display text is never used to infer behavior. */
type NoteCode =
  | "userControl"
  | "controlReturned"
  | "disconnected"
  | "reconnected"
  | "interrupted"
  | "stuck"
  | "declined"
  | "gone"
  | "unusable"
  | "runnerUnusable"
  | "takeoverRequested"
  | "goal"
  | "memoryUsed"
  | "compacting"

/** Why an action was held back; an error without a reason is an execution failure. */
export type ActionReason =
  | "userControl"
  | "userActed"
  | "screenChanged"
  | "disconnected"
  | "declined"
  | "tookControl"
  | "batched"
  | "unexplained"
  | "earlierFailed"
  | "desktopBusy"
  | "taskLimit"
  | "computerInUse"
  | "tooManyTasks"
  | "noTask"

// Each turn and task has its own log (agent/trajectory.py). lib/logs.ts merges a session's; task events carry `task`.
export type RunEvent = { time: number; task?: string } & (
  | {
      type: "start"
      v: 8 // only the current log format is served
      sent?: number // when a message that waited for this run arrived
      kind?: "turn" | "task"
      run?: string
      thread?: string
      session?: string
      parent?: string // for a task, the turn that handed it over
      id?: string // for a task, its id
      agent?: string
      title?: string
      goal: string // a turn's user message, or a task's brief
      computers?: string[] // saved computers the message names, by id
      approvals?: Approvals // the mode when sent; each confirm has the mode at its step
    }
  | {
      type: "note"
      text: string
      code?: NoteCode | null
      data?: {
        seconds?: number
        count?: number
        tool?: string
        rules?: { id: string; text: string }[] // memoryUsed: the user's rules that a task was given
      }
    }
  // A message given to an agent. Its text stays in the runtime, which restores the conversation from it.
  | {
      type: "input"
      agent?: "main"
      // stored with the run, each with its upload name
      attachments?: { file: string; name: string }[]
    }
  // A message the user sent while the run worked, logged once an agent read it (agent/inbox.py)
  | {
      type: "message"
      id: string
      text: string
      sent: number
      computers?: string[] // saved computers it names, by id
    }
  // The conversation's name, made in the background (agent/title.py)
  | { type: "title"; text: string; seconds?: number }
  // The whole plan, resent on each change; the highest version is newest (agent/plan.py)
  | { type: "plan"; version: number; steps: PlannedStep[] }
  // A background task starting or ending (agent/background.py)
  | {
      type: "task"
      state: "started" | "ended" | "stopped" | "failed"
      id: string // its events carry this in `task`
      agent: string // "computer" or "coding"
      brief: string
      title: string // shown while the agent reads the brief
      record?: string // the task's own log
    }
  | {
      type: "model"
      agent?: "main" // set only on the main agent's events
      text: string
      tool_calls: { name: string; args: Record<string, unknown> }[]
      searches?: string[] // queries of the web searches the reply ran ("" for one that only opened a page)
      sources?: { url: string; title: string }[] // the pages they found, each once (title "" if not given)
    }
  | {
      type: "action"
      agent?: "main"
      n: number
      id: string
      tool: string
      args: Record<string, unknown>
      status: "success" | "error"
      result: string
      reason?: ActionReason | null
      answer?: string // for a question to the main agent, the answer alone (tools/plan.py)
      computer?: { id: string; name: string } // the one the main agent created (tools/computers.py)
      screenshot: string | null
    }
  | {
      type: "confirm" // the agent asked the user to approve a step
      id: string
      tool: string
      args: Record<string, unknown>
      consequence: string
      screenshot: string | null
      auto_review: boolean // whether auto review checks it first
    }
  | {
      type: "review" // auto review's verdict, given before the user is asked
      id: string
      allow: boolean
      reason?: string
      error?: string // the review failed or timed out, so the user was asked
    }
  | {
      type: "decision" // how it was answered
      id: string
      outcome: Outcome
      note: string // what the user said with a rejection, or auto review's reason
      by: string // "web", "cli", or "auto" (auto review); empty when the user took the desktop
    }
  | {
      type: "end"
      stop_reason: StopReason
      summary: string // the main agent's reply
      usage: Tokens // all agents together
      cost: Cost | null // null when a model's price is unknown, or a stop cut off a call before its usage was known
      agents: AgentUsage[] // by agent and model, in order of first use
      error?: string // the exception behind an "error" stop, for the report
      error_code?: ErrorCode // the same, as a code
    }
)

/** Tokens a run used. Cache reads and writes are part of input, reasoning part of output. */
export type Tokens = {
  input: number
  cached: number
  cache_write: number
  output: number
  reasoning: number
  searches?: number // web searches, billed apart from tokens; absent from older logs
}

/** One agent's tokens with one model; `cost` is null when the price is unknown. */
export type AgentUsage = {
  agent: string // "main", or a subagent's name in the settings: "computer", "coding"
  model: string
  usage: Tokens
  cost: Cost | null
}

/** US dollars at list prices, by token kind. `input` covers only input neither read from nor written to the cache. */
export type Cost = {
  input: number
  cached: number
  cache_write: number
  output: number
  search?: number // the web searches' fee; absent from older logs
}

type PlannedStep = {
  id: string
  title: string
  done_when: string
  needs: string[]
  status: "pending" | "in_progress" | "completed"
  tasks: string[] // the ids of the tasks working on it
}
export type NoteEvent = Extract<RunEvent, { type: "note" }>
export type ModelEvent = Extract<RunEvent, { type: "model" }>
export type ActionEvent = Extract<RunEvent, { type: "action" }>
export type EndEvent = Extract<RunEvent, { type: "end" }>

// Why a request was turned away: the conversation has a run in progress, a run is using the computer (409), or a
// computer could not be saved or connected.
type Reason = "desktop" | "conversation" | ComputerReason

export class ApiError extends Error {
  status: number
  reason?: Reason

  constructor(status: number, message: string, reason?: Reason) {
    super(message)
    this.status = status
    this.reason = reason
  }
}

export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers:
      init?.headers ??
      (init?.body ? { "Content-Type": "application/json" } : undefined),
  })
  answered(response)
  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new ApiError(
      response.status,
      data.error ?? response.statusText,
      data.reason || undefined
    )
  }
  return data as T
}

const post = <T>(path: string, body: object = {}) =>
  request<T>(path, { method: "POST", body: JSON.stringify(body) })

export const api = {
  status: () => request<Status>("/api/status"),
  // Most recently active first, up to MAX_PAGE. `project`: an id, null for none, or omitted for all. `starred`: true,
  // false, or omitted for both. `before`: the previous page's `next`.
  conversations: ({
    project,
    starred,
    before,
    limit,
  }: {
    project?: string | null
    starred?: boolean
    before?: string | null
    limit?: number
  } = {}) => {
    const query = new URLSearchParams()
    if (project !== undefined) query.set("project", project ?? "")
    if (starred !== undefined) query.set("starred", starred ? "1" : "0")
    if (before) query.set("before", before)
    if (limit) query.set("limit", String(limit))
    const search = query.toString()
    return request<Page<Conversation>>(
      `/api/conversations${search ? `?${search}` : ""}`
    )
  },
  // Oldest first. `thread` may also be any of its runs' ids (from an older link).
  runsOf: (thread: string) =>
    request<RunSummary[]>(`/api/conversations/${thread}/runs`),
  projects: () => request<Project[]>("/api/projects"),
  // Returns the viewer's existing project if one has this name.
  createProject: (name: string) => post<Project>("/api/projects", { name }),
  renameProject: (project: string, name: string) =>
    request<Project>(`/api/projects/${project}`, {
      method: "PATCH",
      body: JSON.stringify({ name }),
    }),
  // Deletes it with its conversations; if one is in use, both stay (409).
  deleteProject: (project: string) =>
    request<{ deleted: string }>(`/api/projects/${project}`, {
      method: "DELETE",
    }),
  // Conversations whose name or text contains the query (storage.said), one hit each, most recently active first.
  search: (query: string, before?: string | null, signal?: AbortSignal) => {
    const params = new URLSearchParams({ q: query })
    if (before) params.set("before", before)
    return request<Page<SearchHit>>(`/api/search?${params}`, { signal })
  },
  // A message to a running conversation steers it, or with `queue` waits for its end. `project` applies only to a new
  // conversation. `computers`: the saved computers named with @, by id, which their work runs on.
  start: ({
    goal,
    choices,
    thread,
    project,
    queue,
    attachments,
    computers,
  }: RunMessage) =>
    post<Started>("/api/runs", {
      goal,
      ...(thread && { thread }),
      ...(attachments?.length && { attachments }),
      ...(computers?.length && { computers }),
      ...(queue && { queue: true }),
      ...(project && !thread && { project }),
      ...choices,
      // So the agents know today's date in the user's time zone.
      timezone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    }),
  // Stores a file before its message is sent (runtime attachments.py); its id goes to `start`.
  upload: (file: Blob, name: string) =>
    request<{ id: string }>(`/api/uploads?name=${encodeURIComponent(name)}`, {
      method: "POST",
      body: file,
      headers: { "Content-Type": file.type },
    }),
  // Stops the session: the main agent's turn and every task.
  stop: (thread: string) => post(`/api/conversations/${thread}/stop`),
  // Withdraws a steering message no agent has read yet (409 once one has).
  withdraw: (run: string, message: string) =>
    request<{ withdrawn: boolean }>(`/api/runs/${run}/messages/${message}`, {
      method: "DELETE",
    }),
  // Deletes every run with its records and screenshots, for good.
  deleteConversation: (thread: string) =>
    request<{ deleted: string[] }>(`/api/conversations/${thread}`, {
      method: "DELETE",
    }),
  renameConversation: (thread: string, title: string) =>
    request<{ thread: string; title: string }>(`/api/conversations/${thread}`, {
      method: "PATCH",
      body: JSON.stringify({ title }),
    }),
  // `project`: an id, or null to move it out.
  moveConversation: (thread: string, project: string | null) =>
    request<{ thread: string; project: string | null }>(
      `/api/conversations/${thread}`,
      { method: "PATCH", body: JSON.stringify({ project }) }
    ),
  starConversation: (thread: string, starred: boolean) =>
    request<{ thread: string; starred: boolean }>(
      `/api/conversations/${thread}`,
      { method: "PATCH", body: JSON.stringify({ starred }) }
    ),
  control: (desktop: string, owner: Owner) =>
    post<DesktopStatus["control"]>(onDesktop(desktop, "control"), { owner }),
  // Doing the step yourself is a takeover instead (control(desktop, "user")).
  approval: (desktop: string, id: string, decision: Decision, message = "") =>
    post<{ id: string; decision: Decision }>(onDesktop(desktop, "approval"), {
      id,
      decision,
      message,
    }),
  // Takes effect from the run's next flagged step.
  setApprovals: (run: string, approvals: Approvals) =>
    post<{ run: string; approvals: Approvals }>(`/api/runs/${run}/approvals`, {
      approvals,
    }),
  live: (desktop: string, sdp: string) =>
    post<RTCSessionDescriptionInit>(onDesktop(desktop, "live"), {
      type: "offer",
      sdp,
    }),
  // The status says which are connected.
  computers: () => request<{ items: SavedComputer[] }>("/api/desktops"),
  // Under an id the runtime makes. Unnamed, a remote computer takes its address; a local one gets a name the
  // runtime picks.
  createComputer: (fields: ComputerFields | { kind: "local" }) =>
    post<SavedComputer>("/api/desktops", fields),
  saveComputer: (id: string, fields: ComputerFields) =>
    request<SavedComputer>(`/api/desktops/${id}`, {
      method: "PUT",
      body: JSON.stringify(fields),
    }),
  deleteComputer: (id: string) =>
    request<{ deleted: string }>(`/api/desktops/${id}`, { method: "DELETE" }),
  // Returns once signed in or with why not (`status`), or fails with the reason it can't start.
  connectComputer: (id: string) =>
    post<{
      connected: string
      status: Pick<DesktopStatus["computer"], "connected" | "detail" | "reason">
    }>(`/api/desktops/${id}/connect`),
  disconnectComputer: (id: string) =>
    post<{ disconnected: string }>(`/api/desktops/${id}/disconnect`),
}

/** `snippet` is the text around the match, or null for a name match. */
export type SearchHit = { conversation: Conversation; snippet: string | null }

// A new run, or the conversation's running one with the message's id.
export type Started = { id: string; thread: string; message?: string }

// Reason prefix, then the client, when someone took the desktop themselves (desktop/routes.py). Any other reason is
// the agent's own (request_takeover).
const TAKEN_OVER = "taken over from "

/** A step awaiting approval or a takeover the agent asked for, on one computer. `id` tells consecutive waits apart. */
export type Waiting =
  | {
      id: string
      run: string
      desktop: string
      on: string | null
      for: "approval"
      consequence: string
    }
  | {
      id: string
      run: string
      desktop: string
      on: string | null
      for: "takeover"
      reason: string
    }

/** Every computer's wait for the user, in computer order. Several tasks may wait at once, each on its own computer. */
export function waitingsOf(status: Status | null): Waiting[] {
  const waits: Waiting[] = []
  for (const desktop of status?.desktops ?? []) {
    const { id: at, approval, control, active } = desktop
    const on = named(status!, at)
    if (approval)
      waits.push({
        id: approval.id,
        run: approval.run,
        desktop: at,
        on,
        for: "approval",
        consequence: approval.consequence,
      })
    const { owner, reason, since } = control
    if (owner === "user" && active && reason && !reason.startsWith(TAKEN_OVER))
      waits.push({
        id: `${active}-${since}`,
        run: active,
        desktop: at,
        on,
        for: "takeover",
        reason,
      })
  }
  return waits
}

/** The first wait for the user on any computer, or null. */
export const waitingOf = (status: Status | null): Waiting | null =>
  waitingsOf(status)[0] ?? null

/** Computer `id`'s name, to say which one a question is about; null when only one is connected. */
const named = (status: Status, id: string) =>
  status.desktops.length > 1
    ? (status.desktops.find((each) => each.id === id)?.name ?? null)
    : null

export function runningOf(
  status: Pick<Status, "running"> | null,
  which: { run: string } | { thread: string }
): Running | null {
  const matches = (each: Running) =>
    "run" in which ? each.run === which.run : each.thread === which.thread
  return status?.running.find(matches) ?? null
}

/** The session in progress that a log belongs to. A task asks from its own log, not from the turn that started it. */
export function sessionOf(
  status: Status | null,
  run: string | undefined
): Running | null {
  if (!run) return null
  return (
    status?.running.find((each) =>
      [each.run, each.turn, ...each.tasks].includes(run)
    ) ?? null
  )
}

export const waitingSession = (status: Status | null): Running | null =>
  sessionOf(status, waitingOf(status)?.run)

/** Since when the user has had this computer; null while the agent has it, or for none. */
export const userSince = (desktop: DesktopStatus | null) =>
  desktop?.control.owner === "user" ? desktop.control.since : null

/** The step one of these logs (a session's) waits for the user to approve, with its computer, or null. */
export function approvalFor(
  status: Status | null,
  logs: readonly string[]
): (Approval & { desktop: string }) | null {
  const on = status?.desktops.find(
    (each) => each.approval && logs.includes(each.approval.run)
  )
  return on
    ? { ...on.approval!, desktop: on.id, on: named(status!, on.id) }
    : null
}

export const eventsUrl = (run: string) => `/api/runs/${run}/events`
/** An uploaded file, before its message is sent (runtime attachments.py). */
export const uploadUrl = (id: string) => `/api/uploads/${id}`

// With a width, a thumbnail of a few KB instead of a few hundred (server.py). Another log's screenshot is named
// "<log>/<file>" (lib/logs.ts).
export function screenshotUrl(run: string, name: string, width?: number) {
  const [log, file] = name.includes("/") ? name.split("/", 2) : [run, name]
  return `/api/runs/${log}/files/${file}${width ? `?w=${width}` : ""}`
}
