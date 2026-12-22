// Code is left as written: fenced blocks (to the closing fence or the reply's end) and inline code.
export const CODE =
  /^[ \t]*(`{3,}|~{3,})[\s\S]*?(?:\n[ \t]*\1|(?![\s\S]))|`[^`\n]+`/gm
// \[ x \] alone on its line, at any indent (a list item's).
const DISPLAY_LINE = /^([ \t]*)(?<!\\)\\\[(.+?)\\\][ \t]*$/gm
// \[ x \] elsewhere, or with \[ and \] on lines of their own; not LaTeX's line break \\[2pt].
const DISPLAY = /(?<!\\)\\\[([\s\S]+?)\\\]/g
const INLINE = /(?<!\\)\\\(([^\n]+?)\\\)/g

function convert(prose: string): string {
  return prose
    .replace(
      DISPLAY_LINE,
      (_, indent: string, body: string) =>
        `${indent}$$\n${indent}${body.trim()}\n${indent}$$`
    )
    .replace(DISPLAY, (_, body: string) => `$$${body}$$`)
    .replace(INLINE, (_, body: string) => `$$${body}$$`)
}

/** `change` applied to the prose between code, which stays as written. */
export function outsideCode(
  text: string,
  change: (prose: string) => string
): string {
  let result = ""
  let from = 0
  for (const code of text.matchAll(CODE)) {
    result += change(text.slice(from, code.index)) + code[0]
    from = code.index + code[0].length
  }
  return result + change(text.slice(from))
}

/** LaTeX \( \) and \[ \] to $$ for Streamdown (vercel/streamdown#194), keeping code and layout. While streaming, an
 * unclosed final formula too, so \[ is not misread as an unfinished link. */
export function dollarMath(text: string, streaming = false): string {
  if (!text.includes("\\(") && !text.includes("\\[")) return text
  const result = outsideCode(text, convert)
  // Pairs are $$ by now, so a \( or \[ left after the last code was opened and never closed.
  const code = [...result.matchAll(CODE)].at(-1)
  const last = code ? code.index + code[0].length : 0
  const open = Math.max(result.lastIndexOf("\\("), result.lastIndexOf("\\["))
  if (!streaming || open < last || result[open - 1] === "\\") return result
  return `${result.slice(0, open)}$$${result.slice(open + 2)}`
}
