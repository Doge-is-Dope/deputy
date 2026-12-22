import { useEffect, useState } from "react"

/** If storage fails (private mode), it lasts for the visit. */
export function useStoredWidth(key: string, fallback: number) {
  const [width, setWidth] = useState(() => {
    try {
      const stored = Number(localStorage.getItem(key))
      return stored > 0 ? stored : fallback
    } catch {
      return fallback
    }
  })

  useEffect(() => {
    try {
      localStorage.setItem(key, String(width))
    } catch {
      // Not stored; it holds until reload.
    }
  }, [key, width])

  return [width, setWidth] as const
}
