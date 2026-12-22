import { useEffect, useState } from "react"

/** Project ids or section names. If storage fails, it lasts for the visit. */
export function useStoredNames(key: string) {
  const [names, setNames] = useState<string[]>(() => {
    try {
      const stored: unknown = JSON.parse(localStorage.getItem(key) ?? "[]")
      return Array.isArray(stored)
        ? stored.filter((item) => typeof item === "string")
        : []
    } catch {
      return []
    }
  })
  useEffect(() => {
    try {
      localStorage.setItem(key, JSON.stringify(names))
    } catch {
      // Not stored; it holds until reload.
    }
  }, [key, names])
  const put = (name: string, included: boolean) =>
    setNames((list) =>
      included
        ? list.includes(name)
          ? list
          : [...list, name]
        : list.filter((item) => item !== name)
    )
  return [names, put, setNames] as const
}
