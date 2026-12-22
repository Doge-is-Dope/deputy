import { useState } from "react"

import { useFlash } from "@/hooks/use-flash"

const COPIED_MS = 2000

/** Plain HTTP from another address has no navigator.clipboard, so it falls back to the click's copy event. */
async function written(text: string): Promise<boolean> {
  if (navigator.clipboard) {
    try {
      await navigator.clipboard.writeText(text)
      return true
    } catch {
      // The copy event may still get through.
    }
  }
  let put = false
  const take = (event: ClipboardEvent) => {
    event.clipboardData?.setData("text/plain", text)
    event.preventDefault()
    put = true
  }
  document.addEventListener("copy", take)
  try {
    document.execCommand("copy")
  } finally {
    document.removeEventListener("copy", take)
  }
  return put
}

/** Briefly confirms a copy. If the browser won't copy, the text is kept to show for copying by hand. */
export function useCopy() {
  const [copied, setCopied] = useFlash<true>(COPIED_MS)
  const [manual, setManual] = useState<string | null>(null)

  async function copy(text: string) {
    if (await written(text)) setCopied(true)
    else setManual(text)
  }

  return { copied: copied === true, manual, copy }
}
