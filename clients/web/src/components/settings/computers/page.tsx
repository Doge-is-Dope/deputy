import { useEffect, useState } from "react"

import { MonitorIcon, PlusIcon, TerminalIcon } from "@/components/icons"
import { showError } from "@/components/notice"
import { ComputerForm } from "@/components/settings/computers/form"
import {
  OsLogo,
  Problem,
  StateLabel,
  Surface,
} from "@/components/settings/computers/parts"
import { ComputerRow, type Failure } from "@/components/settings/computers/row"
import {
  Empty,
  Group,
  Note,
  PageTitle,
  Rows,
  Section,
} from "@/components/settings/layout"
import { Button } from "@/components/ui/button"
import { ActionDialog } from "@/components/ui/dialog"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu"
import { useSavedComputers } from "@/hooks/use-saved-computers"
import {
  ApiError,
  api,
  type ComputerFields,
  type SavedComputer,
  type Status,
} from "@/lib/api"
import { failureText, reasonOf, textOf } from "@/lib/computers"
import { useT } from "@/lib/i18n"

// What the dialog shows: the form for a new Windows computer, or a saved one's form.
type View = { step: "new" } | { step: "edit"; computer: SavedComputer }

/** Saved computers and the runtime's code runner, with their actions. Secrets are write-only: saved shows as saved. */
export function Computers({
  status,
  offline,
}: {
  status: Status | null
  offline: boolean
}) {
  const t = useT()
  const words = t.settings.computer
  const { saved, failed, reload: load } = useSavedComputers()
  // The add or edit dialog. Its view is kept while closing; a form is remade on each open.
  const [dialog, setDialog] = useState<{
    view: View
    open: boolean
    opened: number
  }>({ view: { step: "new" }, open: false, opened: 0 })
  const show = (view: View) =>
    setDialog(({ opened }) => ({ view, open: true, opened: opened + 1 }))
  const closeDialog = () =>
    setDialog((current) => ({ ...current, open: false }))
  // Connect requests from this page, by id, until the status confirms them: true once the request has answered.
  const [requests, setRequests] = useState<Record<string, boolean>>({})
  const [leaving, setLeaving] = useState<string | null>(null) // disconnecting, until the status no longer does
  // Asked about first. Kept while the question closes, so its words don't empty.
  const [deleting, setDeleting] = useState<{
    computer: SavedComputer
    open: boolean
  } | null>(null)
  const [making, setMaking] = useState(false) // a Linux computer is being made here: one at a time
  // Why connecting a computer failed, by id, shown on its row until the next try. A refused sign-in shows there too.
  const [errors, setErrors] = useState<Record<string, Failure>>({})
  const forget = (...ids: string[]) =>
    setErrors((current) => without(current, ids))
  const settle = (ids: string[]) =>
    setRequests((current) => without(current, ids))

  // Reload when the page opens, and when the runtime answers again after being unreachable.
  useEffect(load, [load, offline])

  /** Run `work`. On failure, show the page's own line (`failed`) followed by why. */
  async function act(failed: string, work: () => Promise<unknown>) {
    try {
      await work()
      return true
    } catch (error) {
      showError(`${failed}（${failureText(words, error)}）`)
      return false
    }
  }
  /** Connects a computer; whether it did. Its row shows why one fails; a Linux one, which this host starts, also says
   * so in a toast that begins with `failed`. */
  async function connect(computer: SavedComputer, failed = words.cantConnect) {
    const { id } = computer
    setRequests((current) => ({ ...current, [id]: false }))
    forget(id)
    try {
      await api.connectComputer(id)
      setRequests((current) =>
        id in current ? { ...current, [id]: true } : current
      )
      return true
    } catch (error) {
      settle([id])
      const why = reasonOf(words, error)
      setErrors((current) => ({
        ...current,
        [id]: { why, text: textOf(error) },
      }))
      if (computer.kind === "local")
        showError(failed + failureText(words, error))
      return false
    }
  }
  /** Makes a Linux computer here, named by the runtime, and starts it. One that can't start is deleted again, so no
   * dead row stays or counts toward the limit. */
  async function create() {
    setMaking(true)
    try {
      const made = await api.createComputer({ kind: "local" })
      load()
      if (!(await connect(made, words.cantCreate))) {
        await api.deleteComputer(made.id).catch(() => {})
        forget(made.id)
        load()
      }
    } catch (error) {
      showError(words.cantCreate + failureText(words, error))
    } finally {
      setMaking(false)
    }
  }
  async function disconnect(id: string) {
    forget(id)
    setLeaving(id)
    if (!(await act(words.disconnectFailed, () => api.disconnectComputer(id))))
      setLeaving(null)
  }
  // Its session as the status lists it: connected, starting, or unable to sign in.
  const live = (id: string) => status?.desktops.find((each) => each.id === id)
  const session = (id: string) => live(id) !== undefined
  // Once it has a session (connected by the agent or elsewhere), the session reports its state, so drop the error.
  const settled = Object.keys(errors).filter(session)
  if (settled.length) forget(...settled)
  // A connect request shows until the polled status confirms it: once it has answered and the session is listed, or
  // the session connects. Disconnecting shows until the status no longer lists it.
  const confirmed = Object.entries(requests)
    .filter(
      ([id, returned]) =>
        (returned && session(id)) || live(id)?.computer.connected
    )
    .map(([id]) => id)
  if (confirmed.length) settle(confirmed)
  if (leaving && !session(leaving)) setLeaving(null)
  async function remove({ id, kind }: SavedComputer) {
    const gone = await act(words.deleteFailed, async () => {
      // A remote computer with a session cannot be deleted; a local one is stopped as it is deleted.
      if (kind !== "local" && session(id)) await api.disconnectComputer(id)
      await api.deleteComputer(id)
    })
    if (gone) {
      forget(id)
      load()
    }
    setDeleting((current) => current && { ...current, open: false })
  }
  /** Saves a new or edited computer; null once saved, else why not, to show in the form. */
  async function save(fields: ComputerFields, computer?: SavedComputer) {
    try {
      if (computer) await api.saveComputer(computer.id, fields)
      else await api.createComputer(fields)
    } catch (error) {
      // A secret can't be saved without the key: say which one.
      const what =
        error instanceof ApiError && error.reason === "no_secret_key"
          ? fields.password
            ? "password"
            : "tools"
          : "computer"
      return words.cantSave[what] + failureText(words, error)
    }
    if (computer) forget(computer.id)
    load()
    closeDialog()
    return null
  }

  const runner = status?.code_runner ?? null
  const ready = !offline && saved !== null
  const { view } = dialog
  return (
    <>
      <PageTitle
        action={
          ready && (
            <DropdownMenu>
              <DropdownMenuTrigger
                render={<Button variant="outline" size="sm" />}
              >
                <PlusIcon data-icon="inline-start" className="size-4" />
                {words.add}
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {status?.local_computers && (
                  <DropdownMenuItem
                    disabled={making}
                    onClick={() => void create()}
                  >
                    <OsLogo os="linux" />
                    {words.createLinux}
                  </DropdownMenuItem>
                )}
                <DropdownMenuItem onClick={() => show({ step: "new" })}>
                  <OsLogo os="windows" />
                  {words.connectWindows}
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          )
        }
      >
        {t.settings.computers}
      </PageTitle>
      <Section>
        {!ready ? (
          <Note>{offline || failed ? words.loadFailed : t.common.loading}</Note>
        ) : (
          <Rows>
            {saved.length === 0 && (
              <Empty
                icon={MonitorIcon}
                title={words.empty}
                hint={words.emptyHint}
              />
            )}
            {saved.map((computer) => (
              <ComputerRow
                key={computer.id}
                computer={computer}
                live={leaving === computer.id ? undefined : live(computer.id)}
                connecting={computer.id in requests}
                error={errors[computer.id]}
                onConnect={() => void connect(computer)}
                onDisconnect={() => void disconnect(computer.id)}
                onEdit={() => show({ step: "edit", computer })}
                onDelete={() => setDeleting({ computer, open: true })}
              />
            ))}
          </Rows>
        )}
        {runner && (
          <Group title={words.other}>
            <Rows>
              <div className="py-2.5">
                <div className="flex min-h-9 items-center justify-between gap-6">
                  <span className="flex items-center gap-2.5">
                    <TerminalIcon className="size-4 shrink-0 text-muted-foreground" />
                    {t.settings.codeRunner}
                  </span>
                  <StateLabel
                    state={runner.connected ? "connected" : "failed"}
                  />
                </div>
                {!runner.connected && <Problem text={runner.detail} />}
              </div>
            </Rows>
          </Group>
        )}
      </Section>
      <Surface
        open={dialog.open}
        onOpenChange={(open) => !open && closeDialog()}
      >
        <ComputerForm
          key={dialog.opened}
          computer={view.step === "edit" ? view.computer : undefined}
          onCancel={closeDialog}
          onSave={(fields) =>
            save(fields, view.step === "edit" ? view.computer : undefined)
          }
        />
      </Surface>
      <ActionDialog
        open={!!deleting?.open}
        onOpenChange={(open) =>
          !open && setDeleting((current) => current && { ...current, open })
        }
        title={words.deleteAsk(deleting?.computer.name ?? "")}
        action={t.settings.deleteMemory}
        onAction={() => deleting && void remove(deleting.computer)}
        destructive
        className="sm:max-w-md"
      >
        <p className="text-sm text-muted-foreground">
          {deleting &&
            (deleting.computer.kind === "local"
              ? words.deleteLocal
              : words.deleteDetail(
                  session(deleting.computer.id),
                  deleting.computer.has_password || deleting.computer.has_tools
                ))}
        </p>
      </ActionDialog>
    </>
  )
}

/** `record` without the keys `ids`. */
const without = <T,>(record: Record<string, T>, ids: string[]) =>
  Object.fromEntries(
    Object.entries(record).filter(([key]) => !ids.includes(key))
  )
