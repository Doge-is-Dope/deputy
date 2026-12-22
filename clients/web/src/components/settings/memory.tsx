import { useEffect, useId, useState } from "react"

import { MemoryIcon } from "@/components/icons"
import { MemoryList } from "@/components/memory/list"
import { memoryFailed } from "@/components/memory/notices"
import { Empty, Group, Note, Rows, Section } from "@/components/settings/layout"
import { Button } from "@/components/ui/button"
import { ActionDialog } from "@/components/ui/dialog"
import { Switch } from "@/components/ui/switch"
import type { MemoryChoice } from "@/lib/api"
import { setMemory, useChoices } from "@/lib/choices"
import { useT } from "@/lib/i18n"
import { forgetPersonalMemories, loadMemories, useMemories } from "@/lib/memory"
import { useOpenedSettings } from "@/lib/settings"

const MODES: (keyof MemoryChoice)[] = ["learn", "use"]

/** Switches for learning from interventions and using it (lib/choices.ts), and the user's own rules to edit or delete.
 * A project's rules are in its menu (ProjectMemoryDialog). openMemory opens this page at a rule. */
export function MemoryPage({ onClose }: { onClose?: () => void }) {
  const t = useT()
  const id = useId()
  const { memory: choice } = useChoices()
  const { list, failed } = useMemories()
  const opened = useOpenedSettings()
  useEffect(() => void loadMemories(), [])
  // A deleted rule disappears at once; its notice can undo it (memoryDeleted).
  const rows = (list ?? []).filter((memory) => memory.project === null)

  return (
    <>
      <Section>
        <Rows>
          {MODES.map((mode) => {
            // The label, then what it does in a muted line below it, like the approval modes.
            const words = t.settings.memoryModes[mode]
            return (
              <label
                key={mode}
                className="flex min-h-14 cursor-pointer items-center gap-6 py-2"
              >
                <span className="flex-1">
                  <span id={`${id}-${mode}`} className="block">
                    {words.label}
                  </span>
                  <span
                    id={`${id}-${mode}-description`}
                    className="mt-0.5 block text-xs text-muted-foreground"
                  >
                    {words.description}
                  </span>
                </span>
                <Switch
                  checked={choice[mode]}
                  onCheckedChange={(on) => setMemory({ [mode]: on })}
                  aria-labelledby={`${id}-${mode}`}
                  aria-describedby={`${id}-${mode}-description`}
                />
              </label>
            )
          })}
        </Rows>

        {list === null ? (
          <Note>{failed ? t.settings.memoryLoadFailed : t.common.loading}</Note>
        ) : rows.length === 0 ? (
          <Group title={t.settings.memoryRules}>
            <Empty
              icon={MemoryIcon}
              title={t.settings.memoryEmpty}
              hint={t.settings.memoryEmptyHint}
            />
          </Group>
        ) : (
          <Group
            title={
              <>
                {t.settings.memoryRules}
                <span className="font-normal text-muted-foreground">
                  {" "}
                  · {rows.length}
                </span>
              </>
            }
          >
            <Rows>
              <MemoryList
                memories={rows}
                item={opened.item}
                onClose={onClose}
              />
            </Rows>
            <ResetMemory />
          </Group>
        )}
      </Section>
    </>
  )
}

/** 刪除全部記憶, under the rules while there are any, its text lined up with theirs. Asks first, since it can't be
 * undone. Deletes only the user's own rules, not projects'. */
function ResetMemory() {
  const t = useT()
  const [asking, setAsking] = useState(false)
  async function reset() {
    try {
      await forgetPersonalMemories()
      setAsking(false)
    } catch {
      memoryFailed(t)
    }
  }
  return (
    <>
      <Button
        variant="ghost"
        className="-ml-3 self-start border-l-0 text-destructive hover:bg-destructive/10 hover:text-destructive"
        onClick={() => setAsking(true)}
      >
        {t.settings.resetMemory}
      </Button>
      <ActionDialog
        open={asking}
        onOpenChange={setAsking}
        title={t.settings.resetMemoryAsk}
        action={t.settings.resetMemory}
        onAction={reset}
        destructive
        className="sm:max-w-md"
      >
        <p className="text-sm text-muted-foreground">
          {t.settings.resetMemoryDetail}
        </p>
      </ActionDialog>
    </>
  )
}
