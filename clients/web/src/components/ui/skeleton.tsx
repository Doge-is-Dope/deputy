import { cn } from "cn"

// One placeholder shape: the text color at 10%. Its container pulses, as one animation for all shapes.
function Skeleton({ className, ...props }: React.ComponentProps<"div">) {
  return (
    <div
      data-slot="skeleton"
      className={cn("rounded-md bg-foreground/10", className)}
      {...props}
    />
  )
}

export { Skeleton }
