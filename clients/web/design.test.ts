// The design system's mechanical rules, checked over the source: the type scale, the radius scale, even numbers,
// weights, and how icons are drawn and sized. Each exception is listed with its reason; a stale one fails too.
import { readdirSync, readFileSync } from "node:fs"
import { join, relative } from "node:path"
import { expect, it } from "vitest"

const root = import.meta.dirname
const sources = readdirSync(join(root, "src"), { recursive: true, encoding: "utf8" })
  .filter((path) => /\.tsx?$/.test(path) && !/\.(test|spec)\.tsx?$|\.d\.ts$/.test(path))
  .map((path) => {
    const file = join(root, "src", path)
    return { path: relative(root, file), text: readFileSync(file, "utf8") }
  })

/** Every `file: match` a pattern finds in the source, in order. */
function found(pattern: RegExp, keep: (match: string) => boolean = () => true) {
  return sources.flatMap(({ path, text }) =>
    [...text.matchAll(pattern)].map((m) => m[1] ?? m[0]).filter(keep).map((m) => `${path}: ${m}`)
  )
}

it("sizes text from Tailwind's type scale", () => {
  expect(found(/\btext-\[\d[^\]]*\]/g)).toEqual([
    "src/components/settings/appearance.tsx: text-[0.625rem]", // the letter in a miniature drawing, not text to read
  ])
})

it("rounds corners from the radius scale", () => {
  expect(found(/\brounded(?:-[a-z]+)?-\[(?!inherit\]|calc\(var\(--radius)[^\]]*\]/g)).toEqual([
    "src/components/ui/sidebar.tsx: rounded-[2rem]", // the page card's squircle, as round to the eye as its 20
  ])
})

it("uses even sizes: no quarter spacing steps and no odd pixel values but a hairline", () => {
  expect(found(/(?<![\w.[-])(-?[a-z][a-z-]*-\d+\.(?:25|75))(?![\w.])/g)).toEqual([
    // The settings navigation on a phone: its words on the icons' column, with the page's own padding.
    "src/components/settings/settings-dialog.tsx: px-2.25",
    "src/components/settings/settings-dialog.tsx: pl-2.25",
    "src/components/settings/settings-dialog.tsx: px-2.25",
  ])
  expect(found(/\[-?(\d+)px\]/g, (n) => Number(n) % 2 === 1 && n !== "1")).toEqual([
    "src/components/desktop/remote-screen.tsx: 3", // an optical nudge: the pointer's tip on the live view
    "src/components/desktop/remote-screen.tsx: 3",
  ])
})

it("sets text in weight 400 or 500", () => {
  expect(found(/\bfont-(?:thin|extralight|light|semibold|bold|extrabold|black)\b/g)).toEqual([
    "src/components/settings/appearance.tsx: font-semibold", // the miniature drawing's letter
  ])
})

const icons = sources.find(({ path }) => path === "src/components/icons.tsx")!.text
const iconNames = [...icons.matchAll(/^export (?:const|function) (\w+Icon)\b/gm)].map((m) => m[1])

it("draws icons with the wrapper's line: a stroke width only on a mask's cut", () => {
  const widths = [...icons.matchAll(/<(\w+)[^<>]*\bstrokeWidth=\{[^}]+\}[^<>]*>/g)].map((m) => m[0])
  expect(widths.filter((tag) => !tag.startsWith("<svg") && !tag.includes('stroke="black"'))).toEqual([])
})

it("sizes icons with a class, never width or height", () => {
  expect(found(/<\w+Icon\b[^>]*?\s(?:width|height)=/g)).toEqual([])
})

it("removes icons nothing uses", () => {
  expect(iconNames.length).toBeGreaterThan(0)
  const elsewhere = sources.filter(({ path }) => path !== "src/components/icons.tsx").map(({ text }) => text).join("\n")
  const unused = iconNames.filter(
    (name) =>
      !new RegExp(`\\b${name}\\b`).test(elsewhere) &&
      (icons.match(new RegExp(`\\b${name}\\b`, "g")) ?? []).length < 2
  )
  expect(unused).toEqual([])
})
