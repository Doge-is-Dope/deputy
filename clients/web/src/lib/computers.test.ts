import { describe, expect, it } from "vitest"

import { ApiError, type SavedComputer } from "@/lib/api"
import {
  failureLine,
  failureText,
  fieldsOf,
  isToolsCode,
  reasonOf,
  wordOf,
  type Draft,
} from "@/lib/computers"
import { zhHant } from "@/locales/zh-Hant"

const words = zhHant.settings.computer

const draft = (part: Partial<Draft> = {}): Draft => ({
  name: "",
  address: "10.0.0.5",
  username: "agent",
  domain: "",
  password: "",
  tools_url: "",
  ...part,
})

const saved: SavedComputer = {
  id: "pc",
  name: "PC",
  kind: "rdp",
  address: "10.0.0.5",
  os: "windows",
  username: "agent",
  domain: "",
  tools_address: "",
  has_password: true,
  has_tools: false,
  reason: "",
}

describe("fieldsOf", () => {
  it("makes a new computer a remote one and leaves an empty secret out", () => {
    expect(fieldsOf(draft({ password: "pw" }))).toEqual({
      name: "",
      address: "10.0.0.5",
      username: "agent",
      domain: "",
      kind: "rdp",
      password: "pw",
    })
  })

  it("sends no saved secret again", () => {
    const fields = fieldsOf(draft({ name: "PC" }), saved)
    expect(fields).not.toHaveProperty("password")
    expect(fields).not.toHaveProperty("tools_url")
  })

  it("keeps a local computer's kind when renaming it", () => {
    const local = { ...saved, kind: "local" as const, os: "linux" as const }
    expect(
      fieldsOf(draft({ name: "Lab", address: "", username: "" }), local)
    ).toEqual({
      name: "Lab",
      address: "",
      username: "",
      domain: "",
      kind: "local",
    })
  })
})

describe("isToolsCode", () => {
  const fingerprint = "ab".repeat(32)
  it("takes https://token@host[:port]/fingerprint", () => {
    expect(isToolsCode(`https://tok@pc.example.test:8767/${fingerprint}`)).toBe(
      true
    )
    expect(
      isToolsCode(` https://tok@10.0.0.5/${fingerprint.toUpperCase()}/ `)
    ).toBe(true)
  })

  it("refuses anything else", () => {
    expect(isToolsCode("pc.example.test:8767")).toBe(false)
    expect(isToolsCode(`http://tok@pc/${fingerprint}`)).toBe(false)
    expect(isToolsCode(`https://pc/${fingerprint}`)).toBe(false)
    expect(isToolsCode("https://tok@pc/abc")).toBe(false)
  })
})

describe("reasonOf", () => {
  it("words a known code, and a busy computer", () => {
    expect(reasonOf(words, new ApiError(503, "x", "host_full"))).toBe(
      words.reasons.host_full
    )
    expect(reasonOf(words, new ApiError(409, "x", "desktop"))).toBe(words.busy)
  })

  it("is null for an unknown code, no code, or another error", () => {
    const unknown = new ApiError(400, "x", "brand_new" as never)
    expect(reasonOf(words, unknown)).toBeNull()
    expect(reasonOf(words, new ApiError(400, "x"))).toBeNull()
    expect(reasonOf(words, new Error("x"))).toBeNull()
  })
})

describe("wordOf", () => {
  it("words a known code and nothing else", () => {
    expect(wordOf(words, "user_limit")).toBe("已達上限（2 台）")
    expect(wordOf(words, "")).toBeNull()
    expect(wordOf(words, "toString")).toBeNull()
  })
})

describe("failureText", () => {
  it("is the creation toast's reason, in the page's words when known", () => {
    const full = new ApiError(503, "Brave Badger did not start: …", "host_full")
    expect(words.cantCreate + failureText(words, full)).toBe(
      "無法建立：主機已滿"
    )
    const limit = new ApiError(409, "no new local computer", "user_limit")
    expect(words.cantCreate + failureText(words, limit)).toBe(
      "無法建立：已達上限（2 台）"
    )
    expect(failureText(words, new Error("network down"))).toBe("network down")
  })
})

describe("failureLine", () => {
  it("joins why and the raw error, and is never empty", () => {
    expect(
      failureLine(words, {
        why: words.reasons.unreachable,
        text: "RDP: could not connect",
      })
    ).toBe("連不到這台電腦 · RDP: could not connect")
    expect(failureLine(words, { why: null, text: "raw" })).toBe("raw")
    expect(
      failureLine(words, {
        why: words.reasons.start_failed,
        text: "Lab did not start: no display\nXvfb: cannot open\nmore",
      })
    ).toBe("無法啟動 · Lab did not start: no display")
    expect(failureLine(words, { why: null, text: "" })).toBe(words.failed)
  })
})
