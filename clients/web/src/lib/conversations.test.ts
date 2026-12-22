import { describe, expect, it, vi } from "vitest"

import type { Conversation, RunSummary } from "@/lib/api"
import {
  conversationOf,
  merged,
  nameOf,
  sectionsOf,
  settledStars,
  starAnswered,
  starGiven,
  withStars,
} from "@/lib/conversations"

vi.mock("@/lib/i18n", async () => {
  const { en } = await import("@/locales/en")
  return { t: () => en, locale: () => "en" }
})

const run = (over: Partial<RunSummary>): RunSummary => ({
  id: "r1",
  thread: "r1",
  kind: "turn",
  session: "r1",
  parent: null,
  goal: "Open Notepad and type hello",
  title: null,
  started: 1,
  actions: 0,
  ended: 2,
  failed: false,
  project: null,
  starred: false,
  ...over,
})

const conversation = (over: Partial<Conversation>): Conversation => ({
  id: "r1",
  project: null,
  starred: false,
  title: null,
  goal: "Open Notepad and type hello",
  last: 1,
  latest: run({}),
  ...over,
})

describe("the sidebar's sections", () => {
  it("lists each project's conversations under it, and the rest as recents, in the order given", () => {
    const { projects, recents } = sectionsOf([
      conversation({ id: "r5", last: 5, project: "probe" }),
      conversation({ id: "r1", last: 4, project: "eval" }),
      conversation({ id: "r3", last: 3, project: "eval" }),
      conversation({ id: "r2", last: 2 }),
    ])
    expect(
      projects.map(([name, items]) => [name, items.map((c) => c.id)])
    ).toEqual([
      ["probe", ["r5"]],
      ["eval", ["r1", "r3"]],
    ])
    expect(recents.map((c) => c.id)).toEqual(["r2"])
  })
  it("lists a starred one apart, still in its project, and out of the recents", () => {
    const { starred, projects, recents } = sectionsOf([
      conversation({ id: "r3", last: 3, project: "eval", starred: true }),
      conversation({ id: "r2", last: 2, starred: true }),
      conversation({ id: "r1", last: 1, project: "eval" }),
    ])
    expect(starred.map((c) => c.id)).toEqual(["r3", "r2"])
    expect(projects.map(([, items]) => items.map((c) => c.id))).toEqual([
      ["r3", "r1"],
    ])
    expect(recents).toEqual([])
  })
  it("shows a star just given at once, the other rows as they were", () => {
    const one = conversation({ id: "r1" })
    const two = conversation({ id: "r2", starred: true })
    const given = starGiven(starGiven({}, "r1", true), "r2", true)
    const [starred, kept] = withStars([one, two], given)
    expect(starred).toEqual({ ...one, starred: true })
    expect(kept).toBe(two)
    expect(withStars([undefined], given)).toEqual([undefined])
  })
})

describe("stars given before the lists have them", () => {
  // What the lists say, by conversation; a missing one is held by none.
  const listing = (listed: Record<string, boolean>) => (id: string) =>
    listed[id]

  it("show the last one given while an earlier ask's answer comes in", () => {
    // Starred then unstarred at once: the first answer must not take the second away, nor its list agreeing.
    let stars = starGiven(starGiven({}, "r1", true), "r1", false)
    stars = starAnswered(stars, "r1", true, true)
    expect(stars.r1).toEqual({ starred: false, waiting: 1 })
    expect(settledStars(stars, listing({ r1: false }))).toEqual([])
    stars = starAnswered(stars, "r1", false, true)
    expect(settledStars(stars, listing({ r1: true }))).toEqual([])
    expect(settledStars(stars, listing({ r1: false }))).toEqual(["r1"])
  })

  it("go back to the lists when the runtime does not take one, unless a later one is out", () => {
    expect(starAnswered(starGiven({}, "r1", true), "r1", true, false)).toEqual(
      {}
    )
    let stars = starGiven(starGiven({}, "r1", true), "r1", false)
    stars = starAnswered(stars, "r1", true, false)
    expect(stars.r1).toEqual({ starred: false, waiting: 1 })
    // Answered out of order: an earlier one failing last leaves the later one shown.
    stars = starGiven(starGiven({}, "r1", true), "r1", false)
    stars = starAnswered(stars, "r1", false, true)
    stars = starAnswered(stars, "r1", true, false)
    expect(stars.r1).toEqual({ starred: false, waiting: 0 })
  })

  it("stay until the lists say so, a refresh that failed keeping them, and go where nothing shows them", () => {
    const stars = starAnswered(starGiven({}, "r1", true), "r1", true, true)
    expect(settledStars(stars, listing({ r1: false }))).toEqual([])
    expect(settledStars(stars, listing({ r1: true }))).toEqual(["r1"])
    expect(settledStars(stars, listing({}))).toEqual(["r1"])
  })
})

describe("a conversation's name", () => {
  it("is its first message until it has a title", () => {
    const unnamed = conversation({})
    expect(nameOf(unnamed)).toBe("Open Notepad and type hello")
    expect(nameOf(conversation({ title: "Typing in Notepad" }))).toBe(
      "Typing in Notepad"
    )
    expect(nameOf(conversation({ goal: "" }))).toBe("r1")
  })
})

describe("the lists in one", () => {
  it("has each conversation once, as the list loaded last has it, most recently active first", () => {
    const all = merged([
      [
        conversation({ id: "r1", last: 1 }),
        conversation({ id: "r2", last: 2 }),
      ],
      [
        conversation({ id: "r2", last: 2, project: "eval" }),
        conversation({ id: "r3", last: 3 }),
      ],
    ])
    expect(all.map((c) => [c.id, c.project])).toEqual([
      ["r3", null],
      ["r2", "eval"],
      ["r1", null],
    ])
  })
})

describe("a conversation from its runs", () => {
  it("is what the list shows for it: the first run's message and project, the latest title and run", () => {
    const first = run({
      id: "r1",
      project: "eval",
      starred: true,
      title: "Notepad",
    })
    const second = run({
      id: "r2",
      goal: "and save it",
      started: 3,
      ended: null,
      title: null,
    })
    expect(conversationOf([first, second])).toEqual({
      id: "r1",
      project: "eval",
      starred: true,
      title: "Notepad",
      goal: "Open Notepad and type hello",
      last: 3,
      latest: second,
    })
    expect(conversationOf([])).toBeNull()
  })
})
