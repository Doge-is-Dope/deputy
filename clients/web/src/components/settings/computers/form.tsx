import { useState } from "react"

import { ChevronRightIcon } from "@/components/icons"
import { OsLogo, WithSettingNames } from "@/components/settings/computers/parts"
import { FOLD } from "@/components/sidebar/motion"
import { Button } from "@/components/ui/button"
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from "@/components/ui/collapsible"
import { DialogTitle } from "@/components/ui/dialog"
import { Input } from "@/components/ui/input"
import type { ComputerFields, SavedComputer } from "@/lib/api"
import { fieldsOf, isToolsCode, type Draft } from "@/lib/computers"
import { useT } from "@/lib/i18n"

// What a saved secret shows in place of itself.
const SAVED = "••••••••"

/** A Windows computer reached over Remote Desktop, new or saved (`computer`), or a local one's name alone; its OS gives
 * the title's logo. The rarely needed domain folds under 進階 (open if set). A saved secret shows masked and is kept if
 * left empty. `onSave` answers why it was refused, or null once saved. */
export function ComputerForm({
  computer,
  onCancel,
  onSave,
}: {
  computer?: SavedComputer
  onCancel: () => void
  onSave: (fields: ComputerFields) => Promise<string | null>
}) {
  const t = useT()
  const os = computer?.os ?? "windows"
  const words = t.settings.computer
  const [draft, setDraft] = useState<Draft>({
    name: computer?.name ?? "",
    address: computer?.address ?? "",
    username: computer?.username ?? "",
    domain: computer?.domain ?? "",
    password: "",
    tools_url: "",
  })
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const local = computer?.kind === "local"
  // Saved secrets stay only while where it is and who signs in are unchanged (storage/desktops.py drops them).
  const kept =
    !!computer &&
    draft.address.trim() === computer.address &&
    draft.username === computer.username &&
    draft.domain === computer.domain
  const set = (key: keyof Draft) => (value: string) =>
    setDraft({ ...draft, [key]: value })

  async function submit() {
    // A mistyped code is caught here, in the page's words.
    if (draft.tools_url && !isToolsCode(draft.tools_url))
      return setError(words.cantSave.tools + words.notToolsCode)
    setBusy(true)
    setError(await onSave(fieldsOf(draft, computer)))
    setBusy(false)
  }

  const field = (
    key: keyof Draft,
    name: string,
    {
      placeholder = "",
      type = "text",
      optional = false,
    }: { placeholder?: string; type?: string; optional?: boolean } = {}
  ) => (
    <label className="flex flex-col gap-1">
      <span className="text-xs text-muted-foreground">
        {name}
        {optional && (
          <span className="ml-1 text-muted-foreground/70">
            {words.optional}
          </span>
        )}
      </span>
      <Input
        type={type}
        value={draft[key]}
        placeholder={placeholder}
        autoComplete={type === "password" ? "new-password" : "off"}
        autoFocus={key === "name"}
        onChange={(event) => set(key)(event.target.value)}
      />
    </label>
  )

  const tools = computer?.tools_address
    ? `https://••••••@${computer.tools_address}/…`
    : SAVED // saved before its address was kept apart
  const ready = !!draft.name.trim() || !computer // a new one is named after its address
  const reachable =
    local ||
    (!!draft.address.trim() &&
      !!draft.username.trim() &&
      // It signs in with a password, and refuses an empty one.
      (!!draft.password || (kept && computer.has_password)))

  return (
    <form
      className="flex flex-col gap-4"
      onSubmit={(event) => {
        event.preventDefault()
        void submit()
      }}
    >
      <DialogTitle className="flex h-8 min-w-0 items-center gap-2">
        <OsLogo os={os} className="size-5" />
        <span className="truncate">{computer?.name ?? words.systems[os]}</span>
      </DialogTitle>
      <div className="flex flex-col gap-3">
        {field("name", words.name, {
          placeholder: computer ? "" : words.namePlaceholder,
          optional: !computer,
        })}
        {!local && (
          <>
            {field("address", words.address, {
              placeholder: words.addressPlaceholder,
            })}
            {field("username", words.username)}
            {field("password", words.password, {
              type: "password",
              placeholder: kept && computer.has_password ? SAVED : "",
            })}
            {field("tools_url", words.toolsUrl, {
              placeholder:
                kept && computer.has_tools ? tools : words.toolsPlaceholder,
              optional: true,
            })}
            <Collapsible defaultOpen={!!computer?.domain}>
              <CollapsibleTrigger className="group -ml-2 flex h-8 items-center gap-1 rounded-md px-2 text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50">
                <ChevronRightIcon className="size-4 transition-[rotate] duration-200 ease-(--ease-out) group-data-panel-open:rotate-90 motion-reduce:transition-none" />
                {words.advanced}
              </CollapsibleTrigger>
              <CollapsibleContent className={FOLD}>
                <div className="flex flex-col gap-3 pt-2">
                  {field("domain", words.domain, { optional: true })}
                </div>
              </CollapsibleContent>
            </Collapsible>
          </>
        )}
      </div>
      {error && (
        <p role="alert" className="text-xs leading-5 text-destructive">
          <WithSettingNames text={error} />
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onCancel}>
          {t.common.cancel}
        </Button>
        <Button type="submit" disabled={busy || !ready || !reachable}>
          {computer ? t.settings.saveMemory : words.addAction}
        </Button>
      </div>
    </form>
  )
}
