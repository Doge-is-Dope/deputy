// Rules the main agent saved from the user's steering (runtime memory/routes.py). One list on the page, shown and
// changed by the conversation and the settings.

import { request } from "@/lib/api"
import { store } from "@/lib/store"
import { openSettings } from "@/lib/settings"

/** What taught the rule: a steering message, a decline's reason, a takeover, or anything else said. */
type MemoryKind = "steer" | "decline" | "takeover" | "said"

export type Memory = {
  id: string
  project: string | null // null for the user's own, given everywhere
  text: string
  why: string
  applies: string // the kind of task, app or site
  source: { thread: string; run: string; kind: MemoryKind }
  created: number
  updated: number
  uses: number // tasks handed over with it; kept for a later cleanup, not shown
  last_used: number | null
}

export type MemoryEdit = Partial<Pick<Memory, "text" | "why" | "applies">>

/** A rule from a remember call, with its id from the result. */
export type Remembered = { id: string; text: string }

const path = (id: string) => `/api/memory/${encodeURIComponent(id)}`

const memoryApi = {
  // The user's own and every project's, oldest first; views filter by project.
  list: () => request<Memory[]>("/api/memory"),
  edit: (id: string, edit: MemoryEdit) =>
    request<Memory>(path(id), { method: "PATCH", body: JSON.stringify(edit) }),
  forget: (id: string) =>
    request<{ deleted: string }>(path(id), { method: "DELETE" }),
  // Restores a just-forgotten rule (復原).
  restore: (memory: Memory) =>
    request<Memory>(path(memory.id), {
      method: "PUT",
      body: JSON.stringify(memory),
    }),
}

type Store = {
  list: Memory[] | null // null until first loaded
  failed: boolean
  loading: boolean
  forgotten: ReadonlyMap<string, Memory> // by id, for 復原
}

const memories = store<Store>({
  list: null,
  failed: false,
  loading: false,
  forgotten: new Map(),
})
const newestFirst = (list: Memory[]) =>
  list.toSorted((a, b) => b.created - a.created)
let loading: Promise<void> | null = null

/** One load at a time; callers meanwhile wait for it. */
export function loadMemories(): Promise<void> {
  if (loading) return loading
  memories.set({ ...memories.get(), loading: true })
  loading = memoryApi
    .list()
    .then(
      (list) => ({ list: newestFirst(list), failed: false }),
      () => ({ failed: true })
    )
    .then((loaded) => {
      loading = null
      memories.set({ ...memories.get(), ...loaded, loading: false })
    })
  return loading
}

export const useMemories = memories.use

export async function editMemory(id: string, edit: MemoryEdit) {
  const changed = await memoryApi.edit(id, edit)
  const now = memories.get()
  memories.set({
    ...now,
    list: (now.list ?? []).map((each) => (each.id === id ? changed : each)),
  })
}

/** Kept on the page so it can be restored. */
export async function forgetMemory(id: string) {
  const now = memories.get()
  const memory = now.list?.find((each) => each.id === id)
  await memoryApi.forget(id)
  const forgotten = new Map(now.forgotten)
  if (memory) forgotten.set(id, memory)
  memories.set({
    ...memories.get(),
    list: (memories.get().list ?? []).filter((each) => each.id !== id),
    forgotten,
  })
}

export async function restoreMemory(id: string) {
  const memory = memories.get().forgotten.get(id)
  if (!memory) return
  const restored = await memoryApi.restore(memory)
  const now = memories.get()
  const forgotten = new Map(now.forgotten)
  forgotten.delete(id)
  memories.set({
    ...now,
    list: newestFirst([
      ...(now.list ?? []).filter((each) => each.id !== id),
      restored,
    ]),
    forgotten,
  })
}

/** Permanently forgets the user's own rules, not projects'. Reloads after, since some may be gone even on failure. */
export async function forgetPersonalMemories() {
  const personal = (memories.get().list ?? []).filter(
    (memory) => memory.project === null
  )
  try {
    await Promise.all(personal.map((memory) => memoryApi.forget(memory.id)))
  } finally {
    memories.set({ ...memories.get(), forgotten: new Map() })
    await loadMemories()
  }
}

// A project's rules dialog (project null when closed). It lives beside the settings, outside a phone's sidebar sheet.
type OpenedProjectMemory = {
  project: string | null
  item: string | null
}
const projectMemory = store<OpenedProjectMemory>({
  project: null,
  item: null,
})

export function openProjectMemory(
  project: string | null,
  item: string | null = null
) {
  projectMemory.set({ project, item })
}

export const useOpenedProjectMemory = projectMemory.use

/** A project's rule opens in its project's rules, the user's own in the settings. */
export function openMemory(id: string) {
  const project = memories.get().list?.find((each) => each.id === id)?.project
  if (project) openProjectMemory(project, id)
  else openSettings("memory", id)
}
