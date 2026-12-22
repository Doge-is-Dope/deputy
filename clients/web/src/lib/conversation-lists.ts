import {
  MAX_PAGE,
  PROJECT_PAGE,
  type api,
  type Conversation,
  type Page,
  type Project,
} from "@/lib/api"
import { conversationOf } from "@/lib/conversations"

/** A project's id, or null for the recents. */
export type ListKind = string | null

/** Enough to fill the sidebar. */
const RECENTS_PAGE = 20

/** Latest conversations each refresh reads, for collapsed projects' marks. */
const LATEST_PAGE = 20

const sizeOf = (kind: ListKind) => (kind === null ? RECENTS_PAGE : PROJECT_PAGE)

type Source = Pick<typeof api, "projects" | "conversations" | "runsOf">

type State = {
  projects: Project[] | null
  pages: ReadonlyMap<ListKind, Page<Conversation>> | null
  latest: Conversation[]
  starred: Conversation[] // in any project; never paged
  beyond: Conversation[] // running in a collapsed project but in no list, for its marks
  loading: ReadonlySet<ListKind>
  errors: ReadonlySet<ListKind>
  arrived: ReadonlySet<string>
  failed: boolean
}

/** Sidebar pages and their requests, shared across refreshes, expansion and pagination. */
export class ConversationLists {
  private state: State = {
    projects: null,
    pages: null,
    latest: [],
    starred: [],
    beyond: [],
    loading: new Set(),
    errors: new Set(),
    arrived: new Set(),
    failed: false,
  }
  private listeners = new Set<() => void>()
  // A refresh replaces every page, so it runs alone; loads of different lists run together.
  private refreshing = Promise.resolve()
  private loads = new Set<Promise<void>>()
  private waiting: Promise<void> | null = null
  private running: readonly string[] = []

  private source: Source
  constructor(source: Source) {
    this.source = source
  }

  get = () => this.state
  subscribe = (listener: () => void) => {
    this.listeners.add(listener)
    return () => {
      this.listeners.delete(listener)
    }
  }
  private update(change: Partial<State>) {
    this.state = { ...this.state, ...change }
    for (const listener of this.listeners) listener()
  }
  private alone(work: () => Promise<void>) {
    const next = Promise.allSettled([this.refreshing, ...this.loads]).then(work)
    this.refreshing = next.catch(() => {})
    return next
  }
  private together(work: () => Promise<void>) {
    const next = this.refreshing.then(work)
    const settled = next.catch(() => {})
    this.loads.add(settled)
    void settled.then(() => this.loads.delete(settled))
    return next
  }
  // The recents leave out starred ones so their pages stay full; a project still lists its starred ones.
  private page(kind: ListKind, before: string | null, limit: number) {
    return this.source.conversations({
      project: kind,
      ...(kind === null && { starred: false }),
      before,
      limit,
    })
  }
  private async readStarred() {
    const items: Conversation[] = []
    let before: string | null = null
    do {
      const page = await this.source.conversations({
        starred: true,
        before,
        limit: MAX_PAGE,
      })
      items.push(...page.items)
      before = page.next
    } while (before !== null)
    return items
  }
  private async first(kind: ListKind, count: number) {
    const size = (have: number) =>
      Math.min(MAX_PAGE, Math.max(sizeOf(kind), count - have))
    let page = await this.page(kind, null, size(0))
    while (page.next !== null && page.items.length < count) {
      const next = await this.page(kind, page.next, size(page.items.length))
      page = { items: [...page.items, ...next.items], next: next.next }
    }
    return page
  }

  private async readConversation(thread: string) {
    try {
      const runs = await this.source.runsOf(thread)
      return conversationOf(runs.filter((run) => run.kind === "turn"))
    } catch {
      return null // read again next refresh while running
    }
  }

  /** Read while running and once as they end, then kept. */
  private async readBeyond(held: ReadonlySet<string>) {
    const kept = this.state.beyond.filter((each) => !held.has(each.id))
    const unended = (each: Conversation) => each.latest.ended === null
    const threads = new Set([
      ...this.running.filter((thread) => !held.has(thread)),
      ...kept.filter(unended).map((each) => each.id),
    ])
    const read = await Promise.all(
      [...threads].map((thread) => this.readConversation(thread))
    )
    return [
      ...kept.filter((each) => !threads.has(each.id)),
      ...read.filter((each) => each !== null),
    ]
  }

  /** Unopened projects need only their names. `running` defaults to the last refresh's. */
  refresh = (running?: readonly string[]) => {
    if (running) this.running = running
    if (this.waiting) return this.waiting
    const next = this.alone(async () => {
      this.waiting = null
      try {
        const shown = (kind: ListKind) =>
          this.state.pages?.get(kind)?.items.length ?? 0
        // A project's list waits for the names, so a deleted project is not read.
        const [projects, recents, latest, starred] = await Promise.all([
          this.source.projects(),
          this.first(null, shown(null)),
          this.source.conversations({ limit: LATEST_PAGE }),
          this.readStarred(),
        ])
        const existing = new Set(projects.map((project) => project.id))
        const kinds = [...(this.state.pages?.keys() ?? [])].filter(
          (kind): kind is string => kind !== null && existing.has(kind)
        )
        const pages = await Promise.all(
          kinds.map(
            async (kind) => [kind, await this.first(kind, shown(kind))] as const
          )
        )
        const refreshed = new Map<ListKind, Page<Conversation>>([
          [null, recents],
          ...pages,
        ])
        const beyond = await this.readBeyond(
          new Set(
            [latest, ...refreshed.values(), { items: starred }].flatMap(
              (page) => page.items.map((each) => each.id)
            )
          )
        )
        this.update({
          projects,
          pages: refreshed,
          latest: latest.items,
          starred,
          beyond,
          // A failed next page needs retrying unless the list reached its end or its project was deleted.
          errors: new Set(
            [...this.state.errors].filter(
              (kind) =>
                (kind === null || existing.has(kind)) &&
                refreshed.get(kind)?.next !== null
            )
          ),
          failed: false,
        })
      } catch {
        this.update({ failed: true })
      }
    })
    this.waiting = next
    return next
  }

  /** First page on expansion, next on Show more. Concurrent requests share one load. */
  load = (kind: ListKind) => {
    if (this.state.loading.has(kind)) return
    this.update({ loading: new Set(this.state.loading).add(kind) })
    return this.together(async () => {
      const current = this.state.pages?.get(kind)
      try {
        if (
          kind !== null &&
          this.state.projects &&
          !this.state.projects.some((project) => project.id === kind)
        )
          return
        if (current && current.next === null) return
        const page = await this.page(kind, current?.next ?? null, sizeOf(kind))
        this.update({
          pages: new Map(this.state.pages).set(kind, {
            items: [...(current?.items ?? []), ...page.items],
            next: page.next,
          }),
          errors: new Set(
            [...this.state.errors].filter((each) => each !== kind)
          ),
          arrived: new Set(current ? page.items.map((each) => each.id) : []),
        })
      } catch {
        this.update({ errors: new Set(this.state.errors).add(kind) })
      } finally {
        this.update({
          loading: new Set(
            [...this.state.loading].filter((each) => each !== kind)
          ),
        })
      }
    })
  }

  read = (kind: ListKind) => {
    if (!this.state.pages?.has(kind)) return this.load(kind)
  }
}
