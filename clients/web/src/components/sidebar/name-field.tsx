import { cn } from "cn"

import { isComposing } from "@/lib/keys"

/** A name edited in place over its row. While an input method is composing, Enter and Esc belong to it. */
export function NameField({
  value,
  label,
  className,
  onChange,
  onSave,
  onCancel,
}: {
  value: string
  label: string
  className: string
  onChange: (value: string) => void
  onSave: () => void
  onCancel: () => void
}) {
  return (
    <input
      autoFocus
      value={value}
      aria-label={label}
      onChange={(event) => onChange(event.target.value)}
      // Select the whole name to type over, with the caret at the end and the end of the name in view.
      onFocus={(event) => {
        const field = event.currentTarget
        field.setSelectionRange(0, field.value.length, "forward")
        field.scrollLeft = field.scrollWidth
      }}
      onBlur={onSave}
      onKeyDown={(event) => {
        if (isComposing(event.nativeEvent)) return
        if (event.key === "Enter") onSave()
        if (event.key === "Escape") onCancel()
      }}
      // The page's selection color matches the field's fill; a translucent accent shows on any fill and theme.
      className={cn(
        "selection:bg-[color-mix(in_srgb,var(--theme-accent)_24%,transparent)]",
        className
      )}
    />
  )
}
