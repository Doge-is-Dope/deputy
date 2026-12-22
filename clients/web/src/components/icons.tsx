// One style: a 24×24 grid, round caps and joins, soft corners. Strokes don't scale with the icon (index.css): 1.33px
// as set here, 1.25px at 16px and under.
import {
  useId,
  type ComponentProps,
  type ReactNode,
  type SVGProps,
} from "react"
import { cn } from "cn"

type IconProps = SVGProps<SVGSVGElement>

function Icon({ children, ...props }: IconProps & { children: ReactNode }) {
  return (
    <svg
      viewBox="0 0 24 24"
      width={20}
      height={20}
      fill="none"
      stroke="currentColor"
      strokeWidth={1.33}
      strokeLinecap="round"
      strokeLinejoin="round"
      data-icon=""
      aria-hidden
      {...props}
    >
      {children}
    </svg>
  )
}

// Navigation and layout

export const MonitorIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect x="3" y="4" width="18" height="12.5" rx="3" />
    <path d="M9 20.5h6M12 16.5v4" />
  </Icon>
)

/** New conversation: a pen across a square (16.5 wide, radius 4, like TerminalIcon's) open at its top right, where
    the pen's round end reaches the corner. */
export const ComposeIcon = (props: IconProps) => (
  <Icon data-motion="compose" {...props}>
    <path d="M10.5 3.75H7.75a4 4 0 0 0-4 4v8.5a4 4 0 0 0 4 4h8.5a4 4 0 0 0 4-4V13.5" />
    <path
      data-part="pen"
      d="M17.33 4.13A1.8 1.8 0 0 1 19.87 6.67L11.95 14.59L8.56 15.44L9.41 12.05Z"
    />
  </Icon>
)

/** The web: a globe, its equator and one meridian. `turning`: three meridians 60° apart cross its face from left
    to right, as the globe turns on its axis (index.css globe-turn), while a search is under way. */
export const GlobeIcon = ({
  turning = false,
  ...props
}: IconProps & { turning?: boolean }) => (
  <Icon data-motion={turning ? "globe-turn" : undefined} {...props}>
    <circle cx="12" cy="12" r="8.75" />
    <path d="M3.25 12h17.5" />
    {turning ? (
      [0, 1, 2].map((index) => (
        <path
          key={index}
          data-part="meridian"
          d="M12 3.25a8.75 8.75 0 0 1 0 17.5"
          style={{ animationDelay: `${index * -0.8}s` }}
        />
      ))
    ) : (
      <path d="M12 3.25c2.3 2.45 3.45 5.37 3.45 8.75S14.3 18.3 12 20.75C9.7 18.3 8.55 15.38 8.55 12S9.7 5.7 12 3.25Z" />
    )}
  </Icon>
)

// Search (the sidebar's 搜尋, ⌘K): a magnifying glass.
export const SearchIcon = (props: IconProps) => (
  <Icon data-motion="search" {...props}>
    {/* Hover tilts it about the lens's center. */}
    <g data-part="lens" style={{ transformOrigin: "10.25px 10.25px" }}>
      <circle cx="10.25" cy="10.25" r="7.25" />
      <path d="M15.4 15.4 20.75 20.75" />
    </g>
  </Icon>
)

// A circle the size of the status marks, with a short tail curving out at its lower left.
const BUBBLE =
  "M7.6 19.6A8.75 8.75 0 1 0 4.4 16.4c.1 1.4-.2 2.7-.8 3.9 1.4 0 2.9-.2 4-.7z"

// A conversation in the search's list.
export const ChatIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d={BUBBLE} />
  </Icon>
)

// A question from the main agent or a task: a question mark in a circle.
export const QuestionIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.75" />
    <path d="M9.6 9.6a2.45 2.45 0 1 1 3.7 2.1c-.85.5-1.3 1-1.3 1.9M12 16.6h.01" />
  </Icon>
)

// The signed-in user: head and shoulders in a circle the size of the status marks.
export const PersonIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.75" />
    <circle cx="12" cy="10" r="3" />
    <path d="M6.4 18.2a6.5 6.5 0 0 1 11.2 0" />
  </Icon>
)

/** Settings: a gear of six soft lobes (one at the top) around a small hub, its edge 6.9 to 9.3 from the center. */
export const GearIcon = (props: IconProps) => (
  <Icon data-motion="gear" {...props}>
    {/* Hover turns it about its center. */}
    <g data-part="gear" style={{ transformOrigin: "12px 12px" }}>
      <path d="M18.9 12C18.9 12.31 18.82 12.55 19.1 12.94C19.39 13.32 20.38 13.88 20.63 14.31C20.88 14.75 20.68 15.17 20.58 15.56C20.49 15.94 20.26 16.3 20.05 16.65C19.85 17 19.66 17.38 19.37 17.66C19.08 17.93 18.82 18.31 18.32 18.32C17.82 18.32 16.84 17.74 16.36 17.68C15.88 17.63 15.72 17.82 15.45 17.98C15.18 18.13 14.93 18.18 14.74 18.62C14.55 19.06 14.57 20.2 14.31 20.63C14.06 21.06 13.6 21.1 13.21 21.21C12.83 21.32 12.4 21.3 12 21.3C11.6 21.3 11.17 21.32 10.79 21.21C10.4 21.1 9.94 21.06 9.69 20.63C9.43 20.2 9.45 19.06 9.26 18.62C9.07 18.18 8.82 18.13 8.55 17.98C8.28 17.82 8.12 17.63 7.64 17.68C7.16 17.74 6.18 18.32 5.68 18.32C5.18 18.31 4.92 17.93 4.63 17.66C4.34 17.38 4.15 17 3.95 16.65C3.74 16.3 3.51 15.94 3.42 15.56C3.32 15.17 3.12 14.75 3.37 14.31C3.62 13.88 4.61 13.32 4.9 12.94C5.18 12.55 5.1 12.31 5.1 12C5.1 11.69 5.18 11.45 4.9 11.06C4.61 10.68 3.62 10.12 3.37 9.69C3.12 9.25 3.32 8.83 3.42 8.44C3.51 8.06 3.74 7.7 3.95 7.35C4.15 7 4.34 6.62 4.63 6.34C4.92 6.07 5.18 5.69 5.68 5.68C6.18 5.68 7.16 6.26 7.64 6.32C8.12 6.37 8.28 6.18 8.55 6.02C8.82 5.87 9.07 5.82 9.26 5.38C9.45 4.94 9.43 3.8 9.69 3.37C9.94 2.94 10.4 2.9 10.79 2.79C11.17 2.68 11.6 2.7 12 2.7C12.4 2.7 12.83 2.68 13.21 2.79C13.6 2.9 14.06 2.94 14.31 3.37C14.57 3.8 14.55 4.94 14.74 5.38C14.93 5.82 15.18 5.87 15.45 6.02C15.72 6.18 15.88 6.37 16.36 6.32C16.84 6.26 17.82 5.68 18.32 5.68C18.82 5.69 19.08 6.07 19.37 6.34C19.66 6.62 19.85 7 20.05 7.35C20.26 7.7 20.49 8.06 20.58 8.44C20.68 8.83 20.88 9.25 20.63 9.69C20.38 10.12 19.39 10.68 19.1 11.06C18.82 11.45 18.9 11.69 18.9 12Z" />
      <circle cx="12" cy="12" r="2.75" />
    </g>
  </Icon>
)

export const SparkleIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M12 3.5Q13 11 20.5 12Q13 13 12 20.5Q11 13 3.5 12Q11 11 12 3.5Z" />
  </Icon>
)

/** The sidebar toggle: the panel's edge when open, a small handle inside the left side when closed (index.css morphs
    them). The attributes hold the end state for browsers without CSS geometry properties. */
export const SidebarIcon = ({
  open = true,
  ...props
}: IconProps & { open?: boolean }) => (
  <Icon {...props}>
    <rect x="3" y="4" width="18" height="16" rx="4" />
    <rect
      data-part="edge"
      data-open={open}
      x={open ? 9.5 : 7}
      y={open ? 4 : 8}
      width={open ? 0.01 : 1.5}
      height={open ? 16 : 8}
      rx={open ? 0 : 0.75}
    />
  </Icon>
)

/** Two arrows out to the corners, or in with `inward`. It swaps without animating: turning or flipping the arrows
    passed through a shape that read as neither. */
export const ExpandIcon = ({
  inward = false,
  ...props
}: IconProps & { inward?: boolean }) => (
  <Icon {...props}>
    <path
      d={
        inward
          ? "m14 10 5.5-5.5M19 10h-5V5m-4 9-5.5 5.5M5 14h5v5"
          : "m14 10 5.5-5.5M14.5 4.5h5v5M10 14l-5.5 5.5M9.5 19.5h-5v-5"
      }
    />
  </Icon>
)

/** Add photos and files to a message: a plus. */
export const PlusIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M12 5v14M5 12h14" />
  </Icon>
)

/** An attached file: a sheet (radius 2.5) with a folded top right corner and two lines, the second shorter. */
export const DocumentIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M13.5 3H8a2.5 2.5 0 0 0-2.5 2.5v13A2.5 2.5 0 0 0 8 21h8a2.5 2.5 0 0 0 2.5-2.5V8Z" />
    <path d="M13.5 3v3.5A1.5 1.5 0 0 0 15 8h3.5M9 12.5h6M9 16h4" />
  </Icon>
)

/** Add files (`paperclip`): three nested bends at 45°, 3 apart to stay distinct at 16px; about 20.4 across. */
export const PaperclipIcon = (props: IconProps) => (
  <Icon {...props}>
    <path
      transform="rotate(45 12 12)"
      d="M16.5 7.5v9a4.5 4.5 0 0 1-9 0V6a3 3 0 0 1 6 0v9a1.5 1.5 0 0 1-3 0V9"
    />
  </Icon>
)

/** Try again (`arrow.clockwise`): a circle open at its top right, with an arrowhead at its end. */
export const RetryIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M19.75 12A7.75 7.75 0 1 1 17.5 6.5" />
    <path d="M18.25 3.25V7H14.5" />
  </Icon>
)

export const CloseIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M6.5 6.5l11 11M17.5 6.5l-11 11" />
  </Icon>
)

export const ChevronDownIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M6.5 9.5 12 15l5.5-5.5" />
  </Icon>
)

export const ChevronLeftIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M14.5 6.5 9 12l5.5 5.5" />
  </Icon>
)

export const ChevronRightIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M9.5 6.5 15 12l-5.5 5.5" />
  </Icon>
)

/** Delete: a soft can with a rounded lid tab, bottom corners rounded tangent to the tapered sides; 17.5 tall, 19 with
    the stroke. */
export const TrashIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M4.28 6.85h15.44M8.91 6.85V5.31a2.06 2.06 0 0 1 2.06-2.06h2.06a2.06 2.06 0 0 1 2.06 2.06v1.54" />
    <path d="M5.82 6.85l.81 11.04A3.09 3.09 0 0 0 9.74 20.75h4.52a3.09 3.09 0 0 0 3.09-2.86l.83-11.04M10.46 10.46v5.15M13.54 10.46v5.15" />
  </Icon>
)

/** More: three filled dots, which stay round at 16px where a dotted stroke would thin to specks. */
export const EllipsisIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="5" cy="12" r="1.5" fill="currentColor" stroke="none" />
    <circle cx="12" cy="12" r="1.5" fill="currentColor" stroke="none" />
    <circle cx="19" cy="12" r="1.5" fill="currentColor" stroke="none" />
  </Icon>
)

/** A filled mark in the text color, for the provider logos, drawn as their makers draw them. */
function MarkIcon({ children, ...props }: IconProps & { children: ReactNode }) {
  return (
    <Icon fill="currentColor" stroke="none" {...props}>
      {children}
    </Icon>
  )
}

// Provider marks from LobeHub Icons (https://github.com/lobehub/lobe-icons), each in its own 24-unit grid.
// Copyright (c) 2023 LobeHub, MIT License.
export const OpenAIIcon = (props: IconProps) => (
  <MarkIcon {...props}>
    <path d="M9.205 8.658v-2.26c0-.19.072-.333.238-.428l4.543-2.616c.619-.357 1.356-.523 2.117-.523 2.854 0 4.662 2.212 4.662 4.566 0 .167 0 .357-.024.547l-4.71-2.759a.797.797 0 00-.856 0l-5.97 3.473zm10.609 8.8V12.06c0-.333-.143-.57-.429-.737l-5.97-3.473 1.95-1.118a.433.433 0 01.476 0l4.543 2.617c1.309.76 2.189 2.378 2.189 3.948 0 1.808-1.07 3.473-2.76 4.163zM7.802 12.703l-1.95-1.142c-.167-.095-.239-.238-.239-.428V5.899c0-2.545 1.95-4.472 4.591-4.472 1 0 1.927.333 2.712.928L8.23 5.067c-.285.166-.428.404-.428.737v6.898zM12 15.128l-2.795-1.57v-3.33L12 8.658l2.795 1.57v3.33L12 15.128zm1.796 7.23c-1 0-1.927-.332-2.712-.927l4.686-2.712c.285-.166.428-.404.428-.737v-6.898l1.974 1.142c.167.095.238.238.238.428v5.233c0 2.545-1.974 4.472-4.614 4.472zm-5.637-5.303l-4.544-2.617c-1.308-.761-2.188-2.378-2.188-3.948A4.482 4.482 0 014.21 6.327v5.423c0 .333.143.571.428.738l5.947 3.449-1.95 1.118a.432.432 0 01-.476 0zm-.262 3.9c-2.688 0-4.662-2.021-4.662-4.519 0-.19.024-.38.047-.57l4.686 2.71c.286.167.571.167.856 0l5.97-3.448v2.26c0 .19-.07.333-.237.428l-4.543 2.616c-.619.357-1.356.523-2.117.523zm5.899 2.83a5.947 5.947 0 005.827-4.756C22.287 18.339 24 15.84 24 13.296c0-1.665-.713-3.282-1.998-4.448.119-.5.19-.999.19-1.498 0-3.401-2.759-5.947-5.946-5.947-.642 0-1.26.095-1.88.31A5.962 5.962 0 0010.205 0a5.947 5.947 0 00-5.827 4.757C1.713 5.447 0 7.945 0 10.49c0 1.666.713 3.283 1.998 4.448-.119.5-.19 1-.19 1.499 0 3.401 2.759 5.946 5.946 5.946.642 0 1.26-.095 1.88-.309a5.96 5.96 0 004.162 1.713z" />
  </MarkIcon>
)

export const AnthropicIcon = (props: IconProps) => (
  <MarkIcon {...props}>
    <path d="M13.827 3.52h3.603L24 20h-3.603l-6.57-16.48zm-7.258 0h3.767L16.906 20h-3.674l-1.343-3.461H5.017l-1.344 3.46H0L6.57 3.522zm4.132 9.959L8.453 7.687 6.205 13.48H10.7z" />
  </MarkIcon>
)

// A computer's OS, in its own colours. Dark mode lightens the Windows blue and rims the penguin's black in light grey.
export const WindowsLogoIcon = ({ className, ...props }: IconProps) => (
  <MarkIcon
    className={cn("fill-[#0078d4] dark:fill-[#4cc2ff]", className)}
    {...props}
  >
    <path d="M3 3h8.6v8.6H3zM12.4 3H21v8.6h-8.6zM3 12.4h8.6V21H3zM12.4 12.4H21V21h-8.6z" />
  </MarkIcon>
)

/** A penguin: a black head and body, white belly and eyes, a yellow beak and feet. */
export const LinuxLogoIcon = (props: IconProps) => (
  <MarkIcon {...props}>
    <g className="fill-transparent dark:fill-[#d4d4d4]">
      <ellipse cx="12" cy="14.6" rx="7.2" ry="7.8" />
      <circle cx="12" cy="7.4" r="5.2" />
    </g>
    <g fill="#1c1c1c">
      <ellipse cx="12" cy="14.6" rx="6.4" ry="7" />
      <circle cx="12" cy="7.4" r="4.4" />
    </g>
    <g fill="#fff">
      <ellipse cx="12" cy="15.6" rx="4.3" ry="5.4" />
      <ellipse cx="10.3" cy="6.9" rx="1.15" ry="1.45" />
      <ellipse cx="13.7" cy="6.9" rx="1.15" ry="1.45" />
    </g>
    <g fill="#1c1c1c">
      <circle cx="10.55" cy="7.2" r=".6" />
      <circle cx="13.45" cy="7.2" r=".6" />
    </g>
    <g fill="#f5b50f">
      <ellipse cx="12" cy="9.5" rx="2" ry="1.1" />
      <ellipse cx="8.4" cy="21.2" rx="2.7" ry="1.25" />
      <ellipse cx="15.6" cy="21.2" rx="2.7" ry="1.25" />
    </g>
  </MarkIcon>
)

/** The provider's mark for a "provider:model" spec, or nothing for a provider without one. */
export function ProviderIcon({
  model,
  className,
}: {
  model: string
  className?: string
}) {
  const Mark = { openai: OpenAIIcon, anthropic: AnthropicIcon }[
    model.split(":")[0]
  ]
  return Mark ? <Mark className={className} /> : null
}

export const CheckIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="m5 12.5 4.5 4.5L19 7.5" />
  </Icon>
)

/** Copy: one sheet over another. The back stops 3.5 short of the front, so they read apart at 16px. */
export const CopyIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect x="9.5" y="9.5" width="11" height="11" rx="2.5" />
    <path d="M6 14.5A2.5 2.5 0 0 1 3.5 12V6A2.5 2.5 0 0 1 6 3.5h6A2.5 2.5 0 0 1 14.5 6" />
  </Icon>
)

export const ArrowUpIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M12 19V5M6 11l6-6 6 6" />
  </Icon>
)

export const ArrowDownIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M12 5v14M6 13l6 6 6-6" />
  </Icon>
)

/** Spins unless `still`. A box spins, not the svg: Chrome re-lays out the layers every frame an svg rotates.
 * `className` sizes the glyph (and its line weight); other props go on the box. With an aria-label it's a status. */
export const SpinnerIcon = ({
  className,
  still = false,
  ...props
}: ComponentProps<"span"> & { still?: boolean }) => (
  <span
    role={props["aria-label"] ? "status" : undefined}
    aria-hidden={!props["aria-label"]}
    data-icon=""
    className={
      still ? "inline-flex shrink-0" : "inline-flex shrink-0 animate-spin"
    }
    {...props}
  >
    <Icon className={className}>
      <circle cx="12" cy="12" r="8.75" opacity={0.25} />
      <path d="M20.75 12A8.75 8.75 0 0 0 12 3.25" />
    </Icon>
  </span>
)

export const StopIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect
      x="6"
      y="6"
      width="12"
      height="12"
      rx="2.5"
      fill="currentColor"
      stroke="none"
    />
  </Icon>
)

// Messages and notices

const OFFLINE_SLASH = "M4.4 5.6l14.6 14.6"

// Five points around (12, 12.6), set low to look level with the words; points radius 0.7, inner corners 0.42, top
// at 3.53. STAR_ORIGIN is that center as a share of the icon, for StarButton's turn and grow.
const STAR =
  "M12.65 3.97L14.61 8.63A.42 .42 0 0 0 14.96 8.89L20.02 9.32A.7 .7 0 0 1 20.41 10.54L16.58 13.86A.42 .42 0 0 0 16.44 14.28L17.59 19.21A.7 .7 0 0 1 16.55 19.97L12.22 17.34A.42 .42 0 0 0 11.78 17.34L7.45 19.97A.7 .7 0 0 1 6.41 19.21L7.56 14.28A.42 .42 0 0 0 7.42 13.86L3.59 10.54A.7 .7 0 0 1 3.98 9.32L9.04 8.89A.42 .42 0 0 0 9.39 8.63L11.35 3.97A.7 .7 0 0 1 12.65 3.97Z"
export const STAR_ORIGIN = "50% 52.5%"

/** A starred conversation's mark. Pass fill="currentColor" to fill it once starred. */
export const StarIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d={STAR} />
  </Icon>
)

/** Unstar: the star cut by OfflineIcon's slash. */
export const StarOffIcon = (props: IconProps) => {
  const gap = useId()
  return (
    <Icon {...props}>
      <mask
        id={gap}
        maskUnits="userSpaceOnUse"
        x="0"
        y="0"
        width="24"
        height="24"
      >
        <rect width="24" height="24" fill="white" stroke="none" />
        <path d={OFFLINE_SLASH} stroke="black" strokeWidth={3} />
      </mask>
      <path d={STAR} mask={`url(#${gap})`} />
      <path d={OFFLINE_SLASH} />
    </Icon>
  )
}

/** Offline: whole arcs (r 6 and 12, ±45°) around a dot, cut flat along the slash with a 0.75 gap each side. */
export const OfflineIcon = (props: IconProps) => {
  const gap = useId()
  return (
    <Icon {...props}>
      <mask
        id={gap}
        maskUnits="userSpaceOnUse"
        x="0"
        y="0"
        width="24"
        height="24"
      >
        <rect width="24" height="24" fill="white" stroke="none" />
        {/* The slash's 1.5 plus the gap on each side, in screen pixels. */}
        <path d={OFFLINE_SLASH} stroke="black" strokeWidth={3} />
      </mask>
      <path
        d="M3.51 10.01A12 12 0 0 1 20.49 10.01M7.76 14.26A6 6 0 0 1 16.24 14.26M12 18.5h.01"
        mask={`url(#${gap})`}
      />
      <path d={OFFLINE_SLASH} />
    </Icon>
  )
}

/** Can't reach the service: a plug and socket apart, drawn horizontally and turned 45°. The heads are 11 tall and the
 *  whole is 26.5 long (turned, it spans 20.5). `reaching` moves the halves together and back while reconnecting. */
export const PlugIcon = ({
  reaching,
  ...props
}: IconProps & { reaching?: boolean }) => (
  <Icon {...props}>
    <g
      transform="rotate(-45 12 12)"
      className={reaching ? "plug-reaching" : undefined}
    >
      <g>
        <path d="M-1.25 12H3" />
        <path d="M9.25 6.5h-.75a5.5 5.5 0 0 0 0 11h.75z" />
        <path d="M9.25 9.5h3M9.25 14.5h3" />
      </g>
      <g>
        <path d="M14.75 6.5h.75a5.5 5.5 0 0 1 0 11h-.75z" />
        <path d="M21 12h4.25" />
      </g>
    </g>
  </Icon>
)

export const WarningIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M10.3 4.5a2 2 0 0 1 3.4 0l7 12.1a2 2 0 0 1-1.7 3H5a2 2 0 0 1-1.7-3z" />
    <path d="M12 10v3.5M12 16.5h.01" />
  </Icon>
)

export const InfoIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.75" />
    <path d="M12 11v5.5M12 7.75h.01" />
  </Icon>
)

/** The agent asks for a takeover: a raised hand in one outline, fingers 3.2 wide from x 7.4, a palm bottom of one arc
    (r 7) into a thumb pointing up-left, and lines partway down between the fingers. */
export const HandIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M7.4 13.57L7.4 6.2A1.6 1.6 0 0 1 10.6 6.2L10.6 4.6A1.6 1.6 0 0 1 13.8 4.6L13.8 5.6A1.6 1.6 0 0 1 17 5.6L17 8.2A1.6 1.6 0 0 1 20.2 8.2L20.2 14A7 7 0 0 1 8.25 18.95L4.07 14.77A1.6 1.6 0 0 1 6.33 12.51Z" />
    <path d="M10.6 6.2L10.6 11M13.8 5.6L13.8 11M17 8.2L17 11.6" />
  </Icon>
)

export const ShieldCheckIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M11.3 3.3a2 2 0 0 1 1.4 0l5.5 2a2 2 0 0 1 1.3 1.9v4.3c0 4.3-2.9 7.7-6.8 9.3a2 2 0 0 1-1.4 0C7.4 19.2 4.5 15.8 4.5 11.5V7.2a2 2 0 0 1 1.3-1.9z" />
    <path d="m9 12 2.2 2.2L15.2 10" />
  </Icon>
)

/** The takeover button: HandIcon (same palm and thumb) with only the index up (to y 3), the others folded into
    stepped knuckles with short lines between. Both span 3.6 to 20.2 across and 3 to 21 down, so they match. */
export const PointingHandIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M7.4 13.57L7.4 4.6A1.6 1.6 0 0 1 10.6 4.6L10.6 9.8A1.6 1.6 0 0 1 13.8 9.8L13.8 10.8A1.6 1.6 0 0 1 17 10.8L17 12A1.6 1.6 0 0 1 20.2 12L20.2 14A7 7 0 0 1 8.25 18.95L4.07 14.77A1.6 1.6 0 0 1 6.33 12.51Z" />
    <path d="M10.6 9.8L10.6 12M13.8 10.8L13.8 12.7M17 12L17 13.5" />
  </Icon>
)

/** Hand the desktop back to the agent: a solid pointer entering a screen. */
export const CursorEnterIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M19 10V7a4 4 0 0 0-4-4H7a4 4 0 0 0-4 4v8a4 4 0 0 0 4 4h2.5" />
    <path
      fill="currentColor"
      d="M11.53 12.2a.5.5 0 0 1 .64-.64l8 3a.5.5 0 0 1-.03.94l-3.05.95a1 1 0 0 0-.66.66l-.95 3.05a.5.5 0 0 1-.94.03z"
    />
  </Icon>
)

// The agents

/** An agent working in the background: a robot's head. */
export const AgentIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect x="4.5" y="9.5" width="15" height="11" rx="3.5" />
    <path d="M12 9.5V7M9.25 13.5v2.5M14.75 13.5v2.5M2.75 15h1.75M19.5 15h1.75" />
    <circle cx="12" cy="5.25" r="1.75" />
  </Icon>
)

// The agent's actions

/** A click: the pointer with four short rays around its tip, symmetric about the diagonal. */
export const ClickIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M8.9 3.6l.4 2.5M14.6 5.4l-1.8 1.8M3.6 8.9l2.5.4M5.4 14.6l1.8-1.8" />
    <path d="M9.6 10.4a.6.6 0 0 1 .8-.8l9.5 3.6a.6.6 0 0 1-.04 1.13l-3.7 1.15a1.2 1.2 0 0 0-.79.79l-1.15 3.7a.6.6 0 0 1-1.13.04z" />
  </Icon>
)

export const PointerIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M3.84 4.62A0.9 0.9 0 0 1 4.8 3.66L19.32 9.18A0.9 0.9 0 0 1 19.26 10.88L13.62 12.62A1.8 1.8 0 0 0 12.42 13.82L10.68 19.46A0.9 0.9 0 0 1 8.98 19.52Z" />
  </Icon>
)

/** A drag: a circle where the button went down, a dot along the way, and the click pointer where it was released. */
export const DragIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="4.75" cy="4.75" r="1.75" />
    <path d="M7.6 7.6h.01" />
    <path d="M9.6 10.4a.6.6 0 0 1 .8-.8l9.5 3.6a.6.6 0 0 1-.04 1.13l-3.7 1.15a1.2 1.2 0 0 0-.79.79l-1.15 3.7a.6.6 0 0 1-1.13.04z" />
  </Icon>
)

/** Scrolling: a mouse and its wheel. */
export const ScrollIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect x="6.5" y="3" width="11" height="18" rx="5.5" />
    <path d="M12 7v3.5" />
  </Icon>
)

/** A screenshot: the whole screen in a viewfinder's four corners. */
export const ScreenshotIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M3 7.5v-2A2.5 2.5 0 0 1 5.5 3h2M16.5 3h2A2.5 2.5 0 0 1 21 5.5v2M21 16.5v2a2.5 2.5 0 0 1-2.5 2.5h-2M7.5 21h-2A2.5 2.5 0 0 1 3 18.5v-2" />
    <circle cx="12" cy="12" r="2.75" />
  </Icon>
)

export const ZoomInIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="11" cy="11" r="7" />
    <path d="m20 20-4-4M11 8.25v5.5M8.25 11h5.5" />
  </Icon>
)

export const PencilIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M14.6 5.4a2.8 2.8 0 0 1 4 4L8.5 19.5 4 20.5l1-4.5z" />
    <path d="m13.5 6.5 4 4" />
  </Icon>
)

/** Pressing keys: a keyboard with dots for keys and a space bar. */
export const KeyboardIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect x="2.5" y="6" width="19" height="12" rx="3" />
    <path d="M6.5 10h.01M9.5 10h.01M12.5 10h.01M15.5 10h.01M18 10h.01M8 14.25h8" />
  </Icon>
)

/** A clock: the long hand up at twelve, the short one down to the left. */
export const ClockIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.75" />
    <path d="M12 6.75V12l-2.75 2.75" />
  </Icon>
)

/** The pointer's position: the click pointer, with guides from the top and left edges marking its x and y. */
export const CursorPositionIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M3 10h3.5M10 3v3.5" />
    <path d="M9.6 10.4a.6.6 0 0 1 .8-.8l9.5 3.6a.6.6 0 0 1-.04 1.13l-3.7 1.15a1.2 1.2 0 0 0-.79.79l-1.15 3.7a.6.6 0 0 1-1.13.04z" />
  </Icon>
)

/** Memory: a brain of two three-lobed halves, each with a fold from where the side and bottom lobes meet. */
export const MemoryIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M12 4.72A3.14 3.14 0 0 0 6.4 5.84a4.03 4.03 0 0 0-1.68 7.28A5.15 5.15 0 0 0 12 19.84a5.15 5.15 0 0 0 7.28-6.72 4.03 4.03 0 0 0-1.68-7.28A3.14 3.14 0 0 0 12 4.72z" />
    <path d="M12 4.72v15.12M4.72 13.12a3 3 0 0 0 4.03-1.6M19.28 13.12a3 3 0 0 1-4.03-1.6" />
  </Icon>
)

/** Running a program: a terminal prompt, set a little low in a square 16.5 wide with radius 4, like ComposeIcon's. */
export const TerminalIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect x="3.75" y="3.75" width="16.5" height="16.5" rx="4" />
    <path d="m8 10.25 2.25 2.25L8 14.75M12.75 14.75h3.5" />
  </Icon>
)

/** Listing files: a folder with a tab, 17 by 15.5, with top corner radius 3 and bottom corner radius 3.5. */
export const FolderIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M3.5 7A3 3 0 0 1 6.5 4H9.2A2 2 0 0 1 10.8 4.8L11.7 6A1.25 1.25 0 0 0 12.7 6.5H17.5A3 3 0 0 1 20.5 9.5V16A3.5 3.5 0 0 1 17 19.5H7A3.5 3.5 0 0 1 3.5 16Z" />
  </Icon>
)

/** The shown project: FolderIcon's back cut short by the swung-out flap, drawn in one line so no corner is doubled.
    The flap's slanted edge runs into the bottom left corner. */
export const FolderOpenIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M8.75 10.5H20.1A1.15 1.15 0 0 1 21.2 11.95L19.85 16.95A3.5 3.5 0 0 1 16.47 19.5H7A3.5 3.5 0 0 1 3.5 16V7A3 3 0 0 1 6.5 4H9.2A2 2 0 0 1 10.8 4.8L11.7 6A1.25 1.25 0 0 0 12.7 6.5H16.5A2.5 2.5 0 0 1 19 9V10.5" />
    <path d="M8.75 10.5A2 2 0 0 0 6.85 11.88L4.4 18.6" />
  </Icon>
)

/** FolderIcon unchanged, with a badge filling a 7.5 square centered on its bottom right corner. The folder's line
 *  stops 3.5 short of that square on both edges (about a line's gap at 16 and 20px) and ends round. */
function FolderBadgeIcon({ badge, ...props }: IconProps & { badge: string }) {
  return (
    // The badge's tips pass the grid's right and bottom edges.
    <Icon overflow="visible" {...props}>
      <path d="M13.25 19.5H7A3.5 3.5 0 0 1 3.5 16V7A3 3 0 0 1 6.5 4H9.2A2 2 0 0 1 10.8 4.8L11.7 6A1.25 1.25 0 0 0 12.7 6.5H17.5A3 3 0 0 1 20.5 9.5V12.25" />
      <path d={badge} />
    </Icon>
  )
}

/** New project: a plus across the badge's square, its lines continuing the folder's right and bottom edges. */
export const FolderPlusIcon = (props: IconProps) => (
  <FolderBadgeIcon badge="M20.5 15.75v7.5M16.75 19.5h7.5" {...props} />
)

/** Remove a conversation from its project: a cross from corner to corner of the badge's square. */
export const FolderRemoveIcon = (props: IconProps) => (
  <FolderBadgeIcon
    badge="M16.75 15.75l7.5 7.5M24.25 15.75l-7.5 7.5"
    {...props}
  />
)

export const CodeIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="m8.5 7.5-4.5 4.5 4.5 4.5M15.5 7.5l4.5 4.5-4.5 4.5M13.5 5l-3 14" />
  </Icon>
)

/** Any other action: an open-end wrench on the diagonal, a round head (r 6) with a U-shaped jaw and rounded prong tips
    into a short handle 4.3 wide with a round end. It spans 3.4 to 20.6, centered. */
export const ToolIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M7.05 19.99L11.09 15.95A2.55 2.55 0 0 1 13.41 15.26A6 6 0 0 0 20.6 8.89A1.05 1.05 0 0 0 18.81 8.23L16.53 10.51A2.15 2.15 0 0 1 13.49 7.47L15.77 5.19A1.05 1.05 0 0 0 15.11 3.4A6 6 0 0 0 8.74 10.59A2.55 2.55 0 0 1 8.05 12.91L4.01 16.95A2.15 2.15 0 0 0 7.05 19.99Z" />
  </Icon>
)

// Status of a step of work, shown among the line icons of its actions.

/** Held back: a circle struck through. */
export const NoSignIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.75" />
    <path d="m5.8 18.2 12.4-12.4" />
  </Icon>
)

export const CheckCircleIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.75" />
    <path d="m8.25 12.25 2.5 2.5 5-5" />
  </Icon>
)

/** Not started: eight dashes in a circle, one at the top. At 16px the 1.25 line's round caps add 0.94 per end, so a
    dash looks about twice its gap. */
export const CircleDashedIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M10.63 3.36A8.75 8.75 0 0 1 13.37 3.36M17.14 4.92A8.75 8.75 0 0 1 19.08 6.86M20.64 10.63A8.75 8.75 0 0 1 20.64 13.37M19.08 17.14A8.75 8.75 0 0 1 17.14 19.08M13.37 20.64A8.75 8.75 0 0 1 10.63 20.64M6.86 19.08A8.75 8.75 0 0 1 4.92 17.14M3.36 13.37A8.75 8.75 0 0 1 3.36 10.63M4.92 6.86A8.75 8.75 0 0 1 6.86 4.92" />
  </Icon>
)

/** The plan: two lines, each beside a hollow dot and level with its center. */
export const PlanIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="6.5" cy="6.9" r="2.75" />
    <circle cx="6.5" cy="17.1" r="2.75" />
    <path d="M13.25 6.9h7.75M13.25 17.1h7.75" />
  </Icon>
)

export const XCircleIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.75" />
    <path d="m9.25 9.25 5.5 5.5M14.75 9.25l-5.5 5.5" />
  </Icon>
)

export const PauseCircleIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.75" />
    <path d="M10 9v6M14 9v6" />
  </Icon>
)

// Attachments in the side panel and marking them up

/** An attached picture (`photo`): a frame with a sun at top left and one mountain running from the bottom edge over a
    rounded peak to the right edge, so no line ends inside. */
export const PhotoIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect x="3" y="4.5" width="18" height="15" rx="3.5" />
    <circle cx="8.5" cy="9.5" r="1.75" />
    <path d="M6.5 19.5l6.67-6.89Q14 11.75 15.06 12.32L21 15.5" />
  </Icon>
)

/** Open the markup (`scribble`): a handwritten line with one loop, unlike the pen tool's icon. */
export const ScribbleIcon = (props: IconProps) => (
  <Icon {...props}>
    <path
      transform="matrix(1.12 0 0 1.4 -0.94 -5.69)"
      d="M3.75 18.5c3.1-.3 5.5-3.5 7-6.7 1.2-2.6 1-5.05-.7-5.05-1.9 0-2.6 3.2-1.1 5.7 1.7 2.8 5.2 3.8 7.8 1.8 1-.8 1.9-1.9 2.5-3"
    />
  </Icon>
)

/** The markup's pen (`pencil` without its band), pointing bottom left: round back, straight sides, a short tip eased
    at the shoulders. PencilIcon is for renaming. */
export const PenIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M15.9 4.6a2.8 2.8 0 0 1 4 4L9.1 19.4a1.6 1.6 0 0 1-.7.4l-3.9 1.15a.4.4 0 0 1-.5-.5L5.15 16.6a1.6 1.6 0 0 1 .4-.7Z" />
  </Icon>
)

/** Save the file (`arrow.down.to.line`): an arrow down onto a line. */
export const DownloadIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M12 3.5v12M6.5 10l5.5 5.5 5.5-5.5M4.5 20.5h15" />
  </Icon>
)

/** Draw a rectangle (`square`). */
export const SquareIcon = (props: IconProps) => (
  <Icon {...props}>
    <rect x="3.25" y="3.25" width="17.5" height="17.5" rx="4" />
  </Icon>
)

/** Draw an ellipse (`circle`): the same circle as the status marks. */
export const CircleIcon = (props: IconProps) => (
  <Icon {...props}>
    <circle cx="12" cy="12" r="8.75" />
  </Icon>
)

/** Draw an arrow (`arrow.up.right`). */
export const ArrowUpRightIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M5 19 19 5M9 5h10v10" />
  </Icon>
)

/** Comment on a spot of a picture: an area's dashed corners, with the pointer in its open corner. */
export const CommentIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M3.5 8.5v-2a3 3 0 0 1 3-3h2M12.5 3.5h2a3 3 0 0 1 3 3v2M3.5 12.5v2a3 3 0 0 0 3 3h2" />
    <path d="M11.9 11.6a.6.6 0 0 1 .7-.7l7.9 3a.6.6 0 0 1 0 1.1l-3.1 1.1a1.1 1.1 0 0 0-.65.65l-1.1 3.1a.6.6 0 0 1-1.1 0Z" />
  </Icon>
)

/** Undo (`arrow.uturn.backward`): an arrow pointing back along the top, its line curving down and round under it. */
export const UndoIcon = (props: IconProps) => (
  <Icon {...props}>
    <path d="M8.5 14 3.5 9l5-5M3.5 9h11a6 6 0 0 1 0 12H11" />
  </Icon>
)

/** Redo (`arrow.uturn.forward`): the undo arrow, mirrored. */
export const RedoIcon = (props: IconProps) => (
  <Icon {...props}>
    <path
      transform="matrix(-1 0 0 1 24 0)"
      d="M8.5 14 3.5 9l5-5M3.5 9h11a6 6 0 0 1 0 12H11"
    />
  </Icon>
)
