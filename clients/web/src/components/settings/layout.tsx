import { type ComponentType, type ReactNode, type SVGProps } from "react"

export function PageTitle({
  children,
  action,
}: {
  children: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="flex items-center justify-between gap-4">
      <h2 className="text-xl tracking-tight md:text-2xl">{children}</h2>
      {action}
    </div>
  )
}

/** A page's settings as rows with no card. Groups are 32px apart, since without a box, space separates them. */
export function Section({ children }: { children: ReactNode }) {
  return <div className="mt-6 flex flex-col gap-8">{children}</div>
}

/** Settings under their own heading, where the page title doesn't say what they are, all on the page's column. A
 * group action goes at the right; children after the rows sit 8px under the last. */
export function Group({
  title,
  action,
  note,
  children,
}: {
  title: ReactNode
  action?: ReactNode
  note?: string
  children: ReactNode
}) {
  // Tall enough for an action's button (36px) with or without one, so every heading sits equally far from its rows.
  return (
    <section className="flex flex-col gap-2">
      <div className="flex min-h-9 items-center justify-between gap-4">
        <h3 className="font-medium">{title}</h3>
        {action}
      </div>
      {note && <p className="-mt-1 text-xs text-muted-foreground">{note}</p>}
      {children}
    </section>
  )
}

/** One row of text in place of what the runtime hasn't provided: loading, or why not. Keeps the page's shape. */
export function Note({ children }: { children: ReactNode }) {
  return (
    <p className="flex min-h-14 items-center text-muted-foreground">
      {children}
    </p>
  )
}

export function Rows({ children }: { children: ReactNode }) {
  return <div className="divide-y">{children}</div>
}

/** A setting's label on the left and its value or control on the right; on a narrow screen a wide one wraps below.
 * 56px tall, also with a 36px control (py-2.5), so rows are one height whatever they hold. */
export function Row({
  label,
  children,
}: {
  label: string
  children: ReactNode
}) {
  return (
    <div className="flex min-h-14 flex-wrap items-center justify-between gap-x-6 gap-y-3 py-2.5">
      <div>{label}</div>
      <div className="ml-auto min-w-0 text-right break-words text-muted-foreground">
        {children}
      </div>
    </div>
  )
}

/** An empty state in place of the rows: what they would hold, and how they get added. */
export function Empty({
  icon: Icon,
  title,
  hint,
}: {
  icon: ComponentType<SVGProps<SVGSVGElement>>
  title: string
  hint: string
}) {
  return (
    <div className="flex flex-col items-center gap-1.5 py-7 text-center">
      <Icon className="mb-0.5 size-6 text-muted-foreground" />
      {title}
      <p className="max-w-80 text-xs text-muted-foreground">{hint}</p>
    </div>
  )
}
