/** Lowest first, as agent/models.py LEVELS names them; display names are in settings.efforts. */
export const EFFORTS = [
  "none",
  "minimal",
  "low",
  "medium",
  "high",
  "xhigh",
  "max",
] as const

export type Effort = (typeof EFFORTS)[number]
