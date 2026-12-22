import { useEffect, useState, type ComponentProps } from "react"
import { cn } from "cn"

type MarkdownProps = ComponentProps<
  typeof import("./markdown-content").Markdown
>

let Content: typeof import("./markdown-content").Markdown | null = null
let loading: Promise<void> | null = null

// If the renderer's chunk fails to load, messages still show as plain text, including streamed text.
function PlainMarkdown({ text, className }: MarkdownProps) {
  return (
    <div className={cn("markdown space-y-2.5 whitespace-pre-wrap", className)}>
      {text}
    </div>
  )
}

/** Begin loading before a reply arrives. Every caller shares the same download. */
export function preloadMarkdown(): Promise<void> {
  return (loading ??= import("./markdown-content").then(
    (module) => {
      Content = module.Markdown
    },
    () => {
      Content = PlainMarkdown
    }
  ))
}

/** Keep the conversation's existing placeholder until its text can be laid out once. */
export function useMarkdownReady() {
  const [ready, setReady] = useState(() => Content !== null)
  useEffect(() => {
    let active = true
    void preloadMarkdown().then(() => {
      if (active) setReady(true)
    })
    return () => {
      active = false
    }
  }, [])
  return ready
}

/** One rendered before the renderer loaded re-renders when it arrives, since nothing else may re-render it. */
export function Markdown(props: MarkdownProps) {
  return useMarkdownReady() && Content && <Content {...props} />
}
