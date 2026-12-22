// The open conversation is #/run/<first run's id>, so a reload or a shared link reopens it. No id: a new task.

export const runHref = (run: string | null) => (run ? `#/run/${run}` : "#")

export const runFromHash = () =>
  window.location.hash.match(/^#\/run\/([\w-]+)$/)?.[1] ?? null

export function openRun(run: string | null) {
  window.location.hash = runHref(run).slice(1)
}

// A project's home is #/project/<id>; a conversation started there goes into it.

export const projectHref = (project: string) =>
  `#/project/${encodeURIComponent(project)}`

export const projectFromHash = () => {
  const match = window.location.hash.match(/^#\/project\/(.+)$/)
  return match ? decodeURIComponent(match[1]) : null
}

export function openProject(project: string) {
  window.location.hash = projectHref(project).slice(1)
}
