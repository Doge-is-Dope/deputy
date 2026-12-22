// How a list folds open and shut: the height on the drawer curve, the rows fading with it.
// No slide: a translate throws off the height Base UI measures (the list unfolded 6px short, then snapped).
// No blur: with the rows' fade masks it repaints the whole list every frame.
// The clip sits 2px out (overflow-clip-margin) so focus rings aren't cut; Safari ignores it.
// The height is capped at the list's room on screen (--fold-room, else the screen), or a long list looks like a jump.
// At rest Base UI sets height auto, which min() rejects, so the list takes its own height.
export const FOLD_DURATION = 300 // matches FOLD's duration-300
export const FOLD =
  "h-[min(var(--collapsible-panel-height),var(--fold-room,100svh))] overflow-clip [overflow-clip-margin:2px] transition-[height,opacity] duration-300 ease-(--ease-drawer) data-ending-style:h-0 data-ending-style:opacity-0 data-starting-style:h-0 data-starting-style:opacity-0 motion-reduce:transition-none"

// A dropped project settles on the drawer curve; its row stays hidden until it lands.
export const DROP = { duration: 200, easing: "cubic-bezier(0.32, 0.72, 0, 1)" }

/** Opens a row at its new place, or closes it up at its old one, like FOLD but on the DROP curve. The only row in a
 * list folds too ("fold"), or just fades ("fade") when something takes its place. Returns a cleanup. */
export function fold(
  row: HTMLElement,
  way: "in" | "out",
  alone: "fold" | "fade"
) {
  const gap = parseFloat(getComputedStyle(row.parentElement!).rowGap) || 0
  const side = row.previousElementSibling
    ? "marginTop"
    : row.nextElementSibling
      ? "marginBottom"
      : null
  const shut =
    side || alone === "fold"
      ? { height: "0px", opacity: 0, ...(side && { [side]: `${-gap}px` }) }
      : { opacity: 0 }
  const full =
    side || alone === "fold"
      ? {
          height: `${row.offsetHeight}px`,
          opacity: 1,
          ...(side && { [side]: "0px" }),
        }
      : { opacity: 1 }
  row.style.overflow = "hidden"
  const animation = row.animate(way === "in" ? [shut, full] : [full, shut], {
    ...DROP,
    fill: "forwards",
  })
  return () => {
    animation.cancel()
    row.style.overflow = ""
  }
}
