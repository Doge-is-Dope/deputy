import { useT } from "@/lib/i18n"
import type { Login } from "@/lib/session"

/** The page shown while the runtime rejects it: one line on where to sign in, with no form to fill. */
export function SignedOut({ login }: { login: Login }) {
  const t = useT()
  return (
    <main className="flex min-h-dvh flex-col items-center justify-center gap-2 bg-background px-4 text-center">
      <h1 className="text-base font-medium">
        {login === "proxy" ? t.signedOut.proxy : t.signedOut.token}
      </h1>
      <p className="max-w-sm text-sm text-muted-foreground">
        {login === "proxy" ? t.signedOut.proxyHow : t.signedOut.tokenHow}
      </p>
    </main>
  )
}
