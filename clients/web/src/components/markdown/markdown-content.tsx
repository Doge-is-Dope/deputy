import {
  isValidElement,
  useContext,
  useState,
  type ComponentProps,
  type ReactNode,
} from "react"
import { cn } from "cn"
import { cjk } from "@streamdown/cjk"
import { math } from "@streamdown/math"
import remarkBreaks from "remark-breaks"
import {
  defaultComponents,
  defaultRehypePlugins,
  defaultRemarkPlugins,
  Streamdown,
  useIsCodeFenceIncomplete,
  type Components,
  type ExtraProps,
} from "streamdown"

import { CopyButton } from "@/components/copy-button"
import { ScreenshotViewer } from "@/components/screenshot-viewer"
import { useT } from "@/lib/i18n"
import { CODE, dollarMath, outsideCode } from "@/lib/math"
import { citedSite, hostOf } from "@/lib/format"
import { Favicon, FoundSites } from "@/components/favicon"

// A code block's height in px: the label row (h-9), each code line (leading-5) and the bottom padding (pb-3).
const blockHeight = (code: string) => 36 + 20 * code.split("\n").length + 12

// An unfinished fence ending a streaming reply, with its language line. Held back until the line ends, so the block
// opens with its language rather than a stray backtick, then plaintext, then the name letter by letter.
const OPENING_FENCE = /(^|\n)(`{1,2}|~{1,2}|(`{3,}|~{3,})[^\n`]*)$/
// A table's delimiter row: cells of dashes, each with optional colons.
const DELIMITER = /^\|?[ \t]*:?-+:?[ \t]*(\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$/

/** Renders a streaming table one whole row at a time, holding back an incomplete last row or a trailing line break.
 * The whole table waits for its header and delimiter, or a paragraph of pipes would show first. */
function wholeRows(text: string): string {
  const lines = text.split("\n")
  if (lines.at(-1)?.startsWith("|")) lines.pop()
  else if (lines.at(-1) === "" && lines.at(-2)?.startsWith("|")) lines.pop()
  let start = lines.length
  while (start > 0 && lines[start - 1].startsWith("|")) start--
  const table = lines.slice(start)
  if (table.length && !(table.length >= 2 && DELIMITER.test(table[1])))
    lines.length = start
  return lines.join("\n")
}

// A source cited after the words it backs, as replies write one: "([example.org](https://example.org/…))". Its
// address is <…> with an optional title, or may hold one pair of parentheses, as Wikipedia's do.
const WORDS = String.raw`[\p{L}\p{N}.-]*`
const ADDRESS = String.raw`(?:[^()\s<]|\([^()\s]*\))`
const TARGET = String.raw`(<[^>\n<]+>(?: "[^"\n]*")?|${ADDRESS}+)`
// What follows "](" of a source still being written.
const WRITING = String.raw`(?:<[^>\n<]*(?:>(?: (?:"[^"\n]*"?)?)?)?|${ADDRESS}*(?:\([^()\s]*)?)`
const CITED = new RegExp(String.raw`\((\[(${WORDS})\]\(${TARGET}\))\)`, "gu")
// As much of "[site](address)" as has come.
const SOURCE = String.raw`\[${WORDS}(?:\](?:\(${WRITING}(?:\))?)?)?`
// At the end of the last line: "(" and as much of a source as has come, or of the next one after ", ", or "[site]("
// and part of its address. Not \( or \[, which open formulas, nor ![, a picture, nor a parenthesis right after a
// word, as in code.
const CITING = new RegExp(
  String.raw`(?:(?<![\\A-Za-z0-9_])\((?:${SOURCE})?|(?<=, )${SOURCE}|(?<![\\!])\[${WORDS}\]\(${WRITING})$`,
  "u"
)

/** The text without a source still being written at its end, outside code, so the source shows at once as its chip
 * rather than as characters and an underlined link that later turn into one. */
function citing(text: string): string {
  const start = text.lastIndexOf("\n") + 1
  const line = text.slice(start)
  const code = [...text.matchAll(CODE)].at(-1)
  const inCode =
    (code !== undefined && code.index + code[0].length === text.length) ||
    (line.match(/`/g)?.length ?? 0) % 2 === 1
  return inCode ? text : text.slice(0, start) + line.replace(CITING, "")
}

/** Drops an unfinished fence or table row, or a source still being cited, which render differently until complete. */
const unfinished = (text: string) =>
  wholeRows(citing(text.replace(OPENING_FENCE, "$1")))

/** Fenced code with language and copy controls; an incomplete closing fence is hidden. Off screen it isn't rendered,
 * since each sideways scroller made streaming frames costlier to paint. It keeps its last height, or its lines' height
 * until first seen, so a block rendered anew holds its place. */
function CodeBlock({ code, language }: { code: string; language: string }) {
  const writing = useIsCodeFenceIncomplete()
  const shown = writing ? code.replace(/(^|\n)(`+|~+)$/, "") : code
  return (
    <div
      className="overflow-hidden rounded-xl bg-muted [content-visibility:auto]"
      style={{ containIntrinsicSize: `auto ${blockHeight(shown)}px` }}
    >
      {/* A block with no language is labeled plaintext, in every UI language. */}
      <div className="flex h-9 items-center gap-2 pr-1.5 pl-4 font-mono text-xs text-muted-foreground">
        <span className="min-w-0 flex-1 truncate">
          {language || "plaintext"}
        </span>
        <CopyButton text={code} disabled={writing} />
      </div>
      <pre className="overflow-x-auto px-4 pb-3 font-mono text-sm leading-5">
        {/* Holds a line's height before the first character arrives. */}
        <code>{shown || " "}</code>
      </pre>
    </div>
  )
}

/** Streamdown marks fenced blocks with data-block; leave inline code styling unchanged. */
function Code(props: ComponentProps<"code"> & ExtraProps) {
  if (!("data-block" in props)) return <defaultComponents.code {...props} />
  const { className, children } = props
  return (
    <CodeBlock
      code={typeof children === "string" ? children.replace(/\n$/, "") : ""}
      language={/language-(\S+)/.exec(className ?? "")?.[1] ?? ""}
    />
  )
}

/** Scrollable table with row separators; styles live in index.css. */
function Table({ children }: ComponentProps<"table"> & ExtraProps) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse">{children}</table>
    </div>
  )
}

/** A workspace file's URL through the authenticated API, and its name as written, percent-escapes decoded. */
function workspaceFile(href: string | undefined) {
  const file = /^\/workspace\/([A-Za-z0-9][A-Za-z0-9._-]{0,99})\/(.+)$/.exec(
    href ?? ""
  )
  return file
    ? {
        url: `/api/conversations/${file[1]}/files/${file[2]}`,
        name: decoded(file[2].split("/").at(-1)!),
      }
    : null
}

function decoded(name: string) {
  try {
    return decodeURIComponent(name)
  } catch {
    return name // a stray % left as written
  }
}
// Image files show inline where they are linked. Any other file only downloads.
const PICTURE = /\.(png|jpe?g|webp)$/i

/** An image the coding agent made, up to 320px tall, full size on click, with a download link below. */
function Picture({
  url,
  name,
  children,
}: {
  url: string
  name: string
  children: ReactNode
}) {
  const t = useT()
  const [open, setOpen] = useState(false)
  return (
    <span className="my-1 flex flex-col items-start gap-1.5">
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label={t.composer.attachments.open(name)}
      >
        <img
          src={url}
          alt={name}
          loading="lazy"
          decoding="async"
          className="max-h-80 max-w-full rounded-2xl border object-contain sm:max-w-sm"
        />
      </button>
      <defaultComponents.a href={url} download target="_self">
        {children}
      </defaultComponents.a>
      <ScreenshotViewer
        shots={[{ name, label: name, src: url }]}
        index={open ? 0 : null}
        onIndexChange={(index) => setOpen(index !== null)}
      />
    </span>
  )
}

/** Renders as alt text: loading it would send its URL to any site, and a page the agent read could have filled that
 * URL with what it saw. Images from the workspace are shown. */
function Image({ src, alt }: ComponentProps<"img"> & ExtraProps) {
  const file = workspaceFile(typeof src === "string" ? src : undefined)
  if (file && PICTURE.test(file.name))
    return (
      <Picture url={file.url} name={file.name}>
        {alt || file.name}
      </Picture>
    )
  return alt ?? null
}

/** A cited source: a link whose words are its own site, as a chip with the site's icon; its title shows on hover. */
function Source({
  href,
  site,
  words,
  title,
}: {
  href: string
  site: string
  words: string
  title?: string
}) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      title={title || href}
      aria-label={title ? `${words}: ${title}` : words}
      className="mx-0.5 inline-flex h-5 max-w-56 items-center gap-1 rounded-full border border-border px-2 align-[-0.2em] text-xs leading-none text-muted-foreground no-underline outline-none hover:border-foreground/20 hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
    >
      <Favicon host={site} className="size-3 rounded-sm" />
      {/* Centred on its lowercase letters, as a site's name mostly is; the padding keeps ascenders and descenders
          clear of the clip. */}
      <span className="-my-1 truncate py-1 [text-box:trim-both_ex_alphabetic]">
        {words}
      </span>
    </a>
  )
}

/** The words of rendered markdown: while a reply streams, each character is an element of its own. */
function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node)
  if (Array.isArray(node)) return node.map(textOf).join("")
  if (isValidElement<{ children?: ReactNode }>(node))
    return textOf(node.props.children)
  return ""
}

/** Workspace paths download through the authenticated API; an image shows where it is linked. A link named by its
 * own site is a cited source. */
function Link({ href, children, ...props }: ComponentProps<"a"> & ExtraProps) {
  const words = textOf(children)
  const site = href === undefined ? null : citedSite(words, href)
  const found = useContext(FoundSites)
  if (site !== null)
    return <Source href={href!} site={site} words={words} title={props.title} />
  // A page the searches found, linked by the reply's own words: its site's icon, in the sources' quieter ink.
  const host = href === undefined ? null : hostOf(href)
  if (host !== null && found.has(host))
    return (
      <a
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        title={props.title || href}
        className="rounded-sm text-muted-foreground no-underline outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50"
      >
        <Favicon
          host={host}
          className="mr-1 inline-block size-3.5 rounded-full align-[-0.15em]"
        />
        {children}
      </a>
    )
  const file = workspaceFile(href)
  if (file && PICTURE.test(file.name))
    return (
      <Picture url={file.url} name={file.name}>
        {children}
      </Picture>
    )
  if (file)
    return (
      <defaultComponents.a {...props} href={file.url} download target="_self">
        {children}
      </defaultComponents.a>
    )
  return (
    <defaultComponents.a {...props} href={href}>
      {children}
    </defaultComponents.a>
  )
}

// Streamdown re-renders a message whenever a prop is a new object, so each one is created once, here.
const COMPONENTS: Components = { code: Code, table: Table, img: Image, a: Link }
// KaTeX renders math (its stylesheet is in index.css), from $$ only, since a single $ is a price (lib/math.ts).
const PLUGINS = { cjk, math }
// Keep each line break the model wrote, as plain text would show it.
const REMARK = [...Object.values(defaultRemarkPlugins), remarkBreaks]
// Render raw HTML as text so content such as <Enter> is preserved.
const REHYPE = [defaultRehypePlugins.sanitize, defaultRehypePlugins.harden]
const LINKS = { enabled: false }
// Animate by character: word-based splitting would reveal an entire Chinese phrase at once.
const FADE = { sep: "char" } as const

/** A whole source without the parentheses around it, which its chip replaces. Code stays as written. */
function sources(text: string): string {
  return outsideCode(text, (prose) =>
    prose.replace(
      CITED,
      (whole, link: string, words: string, target: string) =>
        citedSite(words, target.replace(/^<([^>]*)>.*$/u, "$1")) ? link : whole
    )
  )
}

/** Render static or streaming markdown with Streamdown and the app's element styles. */
export function Markdown({
  text,
  streaming = false,
  className,
}: {
  text: string
  streaming?: boolean
  className?: string
}) {
  return (
    <Streamdown
      mode={streaming ? "streaming" : "static"}
      isAnimating={streaming}
      animated={FADE}
      className={cn("markdown space-y-2.5", className)}
      components={COMPONENTS}
      plugins={PLUGINS}
      remarkPlugins={REMARK}
      rehypePlugins={REHYPE}
      controls={false}
      linkSafety={LINKS}
    >
      {dollarMath(
        sources(
          (streaming ? unfinished(text) : text).replaceAll(
            "](sandbox:/workspace/",
            "](/workspace/"
          )
        ),
        streaming
      )}
    </Streamdown>
  )
}
