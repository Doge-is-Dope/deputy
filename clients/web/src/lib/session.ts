// Sign-in (runtime auth). The runtime keeps no session: the page sends a token cookie or the proxy's with every
// request. Who the page is signed in as lives here (useSession).

import { store } from "@/lib/store"

export type Login = "token" | "proxy"

/** auth.base.Identity: an id safe as a key, and the name to show. */
export type User = { id: string; name: string }

/** Nobody until the runtime has said, e.g. while it can't be reached. */
type Session = { user: User | null; login: Login | null }

// So a runtime or proxy that never answers shows as unreachable.
const WAIT = 5000

const session = store<Session>({ user: null, login: null })
let asking: Promise<Login | null> | null = null

export const useSession = session.use

/** Null when the runtime answers or can't be reached; how to sign in when it refuses. One request at a time. */
function ask(): Promise<Login | null> {
  asking ??= fetch("/api/session", { signal: AbortSignal.timeout(WAIT) })
    .then(async (response) => {
      const answer = await response.json().catch(() => ({}))
      if (response.status === 401)
        return answer.login === "proxy" ? "proxy" : "token"
      if (response.ok && typeof answer.id === "string") {
        const login = ["token", "proxy"].includes(answer.login)
          ? answer.login
          : null
        session.set({ user: { id: answer.id, name: answer.name }, login })
      }
      return null
    })
    .catch(() => null)
    .finally(() => (asking = null))
  return asking
}

/** A 401 means a sign-out meanwhile (e.g. a new token after a restart), so the page reloads. Any other response
 * while the page doesn't know who it is (the runtime was down at load) is the moment to ask. */
export function answered(response: Response) {
  if (response.status === 401) window.location.reload()
  else if (response.ok && !session.get().user) void ask()
}

/** Drops the token cookie and reloads. */
export async function signOut() {
  await fetch("/api/logout", { method: "POST" }).catch(() => null)
  window.location.reload()
}

/** Takes the token from the printed link (#token=…, never sent by the browser) and removes it from the address.
 * Null when signed in or unreachable (reported elsewhere), else how to sign in. */
export async function signIn(): Promise<Login | null> {
  const token = window.location.hash.match(/^#token=(.+)$/)?.[1]
  if (token) {
    history.replaceState(
      null,
      "",
      window.location.pathname + window.location.search
    )
    await fetch("/api/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: decodeURIComponent(token) }),
      signal: AbortSignal.timeout(WAIT),
    }).catch(() => null)
  }
  return ask()
}
