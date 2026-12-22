import { createContext, useContext, useState } from "react"
import { cn } from "cn"

import { GlobeIcon } from "@/components/icons"

const SIZE = 32

/** The sites the conversation's web searches found. Only theirs get icons: asking for any other site's would send
 * its name out, and a reply's words could have been steered by a page to carry data in one. */
export const FoundSites = createContext<ReadonlySet<string>>(new Set())

/** A site's icon, which the browser fetches from Google's favicon service with the parameters ChatGPT uses. For a
 * site without one it still sends a picture, a 16-pixel gray globe, which the browser shows despite the 404 and
 * without the CORS headers that would let us read the status: anything under the 32 pixels asked for gets our
 * globe instead. */
export function Favicon({
  host,
  className,
}: {
  host: string
  className?: string
}) {
  const [failed, setFailed] = useState(false)
  const found = useContext(FoundSites)
  if (failed || !found.has(host))
    return <GlobeIcon className={cn("shrink-0", className)} />
  return (
    <img
      src={`https://t0.gstatic.com/faviconV2?client=SOCIAL&type=FAVICON&fallback_opts=TYPE,SIZE,URL&url=${encodeURIComponent(`https://${host}`)}&size=${SIZE}`}
      alt=""
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(true)}
      onLoad={(event) => {
        if (event.currentTarget.naturalWidth < SIZE) setFailed(true)
      }}
      className={cn("shrink-0", className)}
    />
  )
}
