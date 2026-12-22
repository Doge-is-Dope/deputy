import {
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
  useState,
} from "react"
import type { PDFDocumentProxy, PDFPageProxy, RenderTask } from "pdfjs-dist"
import worker from "pdfjs-dist/build/pdf.worker.min.mjs?url"

import { Spinner } from "@/components/ui/spinner"
import { useT } from "@/lib/i18n"

/** Opens the document with pdf.js, loaded on first use. It gets a copy of the bytes, since pdf.js takes the buffer. */
async function read(data: ArrayBuffer) {
  const pdfjs = await import("pdfjs-dist")
  pdfjs.GlobalWorkerOptions.workerSrc = worker
  // Data pdf.js reads besides the PDF (see vite.config.ts). Without it, Chinese in fonts the file doesn't embed and
  // scanned pages (JPEG 2000, JBIG2) come out blank.
  const at = (folder: string) =>
    new URL(`${import.meta.env.BASE_URL}pdfjs/${folder}/`, location.href).href
  return pdfjs.getDocument({
    data: data.slice(0),
    cMapUrl: at("cmaps"),
    cMapPacked: true,
    standardFontDataUrl: at("standard_fonts"),
    wasmUrl: at("wasm"),
    iccUrl: at("iccs"),
  })
}

/** How large the pages are shown: as wide as the panel, or a percentage of their printed size. */
export type Zoom = "fit" | number

// Each tab's zoom and scroll, kept while the page is open, so a tab switched away from comes back where it was.
const left = new Map<string, { zoom: Zoom; top: number; left: number }>()
const place = (key: string) => left.get(key) ?? { zoom: "fit", top: 0, left: 0 }
export const zoomOf = (key: string) => place(key).zoom
export const keepZoom = (key: string, zoom: Zoom) =>
  left.set(key, { ...place(key), zoom })

// A PDF measures in points (72 per inch) and the page in CSS pixels (96 per inch), so at 100% a page is printed size.
const POINT = 96 / 72

type Size = { width: number; height: number } // in points

// After a zoom or resize, nearby pages redraw once it holds still this long; the old drawing stretches meanwhile.
const SETTLE_MS = 150
// The most pixels a page is drawn with. Past about this, a phone's browser draws nothing at all.
const MOST_PIXELS = 16_000_000

/** One page at `scale` (CSS pixels per point), drawn while in view and blank outside it. Until it has been read, it
 * takes the first page's size. A new scale draws it again off screen, replacing what is shown once done. */
function Page({
  doc,
  number,
  size,
  scale,
  maxWidth,
  scroller,
}: {
  doc: PDFDocumentProxy
  number: number
  size: Size
  scale: number
  maxWidth: number
  scroller: HTMLElement
}) {
  const t = useT()
  const box = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const [own, setOwn] = useState<Size | null>(null)
  // Whether it is in view, has drawn at least once since it entered, and failed to draw.
  const [visible, setVisible] = useState(false)
  const [drawn, setDrawn] = useState(false)
  const [broken, setBroken] = useState(false)
  useEffect(() => {
    const observer = new IntersectionObserver(
      ([entry]) => {
        setVisible(entry.isIntersecting)
        if (!entry.isIntersecting) {
          setDrawn(false)
          setBroken(false)
        }
      },
      { root: scroller }
    )
    observer.observe(box.current!)
    return () => observer.disconnect()
  }, [scroller])
  useEffect(() => {
    const target = canvas.current!
    if (!visible) {
      target.width = target.height = 0
      return
    }
    let gone = false
    let task: RenderTask | null = null
    // Keep the current pixels on screen until their replacement is ready.
    const draw = async () => {
      let page: PDFPageProxy | undefined
      const offscreen = document.createElement("canvas")
      try {
        page = await doc.getPage(number)
        if (gone) return
        const base = page.getViewport({ scale: 1 })
        setOwn({ width: base.width, height: base.height })
        const wanted = Math.min(scale, maxWidth / base.width) * devicePixelRatio
        const pixels = base.width * base.height * wanted * wanted
        const viewport = page.getViewport({
          scale: wanted * Math.min(1, Math.sqrt(MOST_PIXELS / pixels)),
        })
        offscreen.width = Math.round(viewport.width)
        offscreen.height = Math.round(viewport.height)
        task = page.render({ canvas: offscreen, viewport })
        await task.promise
        if (gone) return
        target.width = offscreen.width
        target.height = offscreen.height
        target.getContext("2d")!.drawImage(offscreen, 0, 0)
        setDrawn(true)
      } catch (error) {
        // Cancelled for a newer drawing, or because it scrolled away. Any other error stops the spinner and says so.
        if (!gone && (error as Error).name !== "RenderingCancelledException")
          setBroken(true)
      } finally {
        // The displayed canvas already has the pixels. Release the render surface and decoded page objects.
        offscreen.width = offscreen.height = 0
        page?.cleanup()
      }
    }
    // Draw at once the first time. After a size change, wait until it holds still.
    const timer = window.setTimeout(draw, target.width ? SETTLE_MS : 0)
    return () => {
      gone = true
      window.clearTimeout(timer)
      task?.cancel()
    }
  }, [doc, number, visible, scale, maxWidth])
  const shown = own ?? size
  return (
    <div
      ref={box}
      className="relative shrink-0 bg-white ring-1 ring-foreground/5"
      style={{
        width: Math.min(shown.width * scale, maxWidth),
        aspectRatio: `${shown.width} / ${shown.height}`,
      }}
    >
      <canvas
        ref={canvas}
        width={0}
        height={0}
        aria-hidden
        className="absolute inset-0 size-full"
      />
      {broken ? (
        <p className="absolute inset-0 flex items-center justify-center text-sm text-neutral-500">
          {t.tabs.pageFailed}
        </p>
      ) : (
        visible &&
        !drawn && (
          <div className="absolute inset-0 flex items-center justify-center">
            {/* A page that takes a while (a scan) shows a spinner after a moment. */}
            <Spinner className="size-5 animate-in text-neutral-400 delay-300 duration-200 fill-mode-backwards fade-in" />
          </div>
        )
      )}
    </div>
  )
}

/** A PDF's pages, one under another, drawn here to look the same everywhere (some phone browsers lack a viewer).
 * Reports the share of printed size that fits the panel (`onFit`) and the page in view (`onPage`). */
export function PdfPages({
  data,
  name,
  memory,
  zoom,
  onFit,
  onPage,
}: {
  data: ArrayBuffer
  name: string
  memory: string // the key its place is kept under (zoomOf)
  zoom: Zoom
  onFit: (percent: number) => void
  onPage: (page: { at: number; of: number }) => void
}) {
  const t = useT()
  const [doc, setDoc] = useState<{ doc: PDFDocumentProxy; first: Size } | null>(
    null
  )
  const [failed, setFailed] = useState(false)
  const [scroller, setScroller] = useState<HTMLElement | null>(null)
  const [column, setColumn] = useState(0)
  useEffect(() => {
    let gone = false
    // The loading task. Destroying it when the tab goes releases the document and its worker.
    const task = read(data)
    task
      .then(async (loading) => {
        const opened = await loading.promise
        if (gone) return
        const first = (await opened.getPage(1)).getViewport({ scale: 1 })
        if (!gone)
          setDoc({
            doc: opened,
            first: { width: first.width, height: first.height },
          })
      })
      .catch(() => !gone && setFailed(true))
    return () => {
      gone = true
      void task.then((loading) => loading.destroy()).catch(() => {})
    }
  }, [data])
  // The width across the panel, minus its padding.
  useEffect(() => {
    if (!scroller) return
    const observer = new ResizeObserver(([entry]) =>
      setColumn(entry.contentRect.width)
    )
    observer.observe(scroller)
    return () => observer.disconnect()
  }, [scroller])
  // The whole percentage is only a label. Rounding the drawing scale up can create a horizontal scrollbar.
  const fitScale = doc ? column / doc.first.width : 0
  const fitPercent = Math.round((fitScale / POINT) * 100)
  useEffect(() => {
    if (fitPercent) onFit(fitPercent)
  }, [fitPercent, onFit])
  // Restore where it was left once its pages are laid out, and keep that updated as it scrolls.
  const laidOut = !!scroller && fitScale > 0
  useLayoutEffect(() => {
    if (!laidOut) return
    const { top, left: across } = place(memory)
    scroller!.scrollTo(across, top)
  }, [laidOut, memory, scroller])
  const keepPlace = () => {
    if (scroller)
      left.set(memory, {
        ...place(memory),
        top: scroller.scrollTop,
        left: scroller.scrollLeft,
      })
  }
  // The page across the middle of the view, or the last one starting above it; reported only when it changes.
  const shownPage = useRef("")
  const showPage = () => {
    const pages = scroller?.firstElementChild?.children
    if (!scroller || !pages?.length) return
    const middle =
      scroller.getBoundingClientRect().top + scroller.clientHeight / 2
    let at = 1
    while (at < pages.length && pages[at].getBoundingClientRect().top <= middle)
      at++
    if (shownPage.current === `${at}/${pages.length}`) return
    shownPage.current = `${at}/${pages.length}`
    onPage({ at, of: pages.length })
  }
  // Also report it once laid out, and when a zoom or a wider panel changes the pages' heights.
  const showPageNow = useEffectEvent(showPage)
  useEffect(() => showPageNow(), [laidOut, zoom, column, doc])
  if (failed)
    return (
      <p className="flex size-full items-center justify-center text-sm text-muted-foreground">
        {t.tabs.loadFailed}
      </p>
    )
  if (!doc)
    return (
      <div className="flex size-full items-center justify-center">
        <Spinner className="size-5 text-muted-foreground" />
      </div>
    )
  const scale = zoom === "fit" ? fitScale : (zoom / 100) * POINT
  // A wider page in a mixed-size document still has to fit the column.
  const maxWidth = zoom === "fit" ? column : Infinity
  return (
    // Reaches the panel's edges, so scrollbars sit at its sides and shadows aren't clipped; wide pages scroll sideways.
    <div
      ref={setScroller}
      onScroll={() => {
        keepPlace()
        showPage()
      }}
      aria-label={name}
      className="-mx-4 h-full overflow-auto px-4 py-2"
    >
      {laidOut && (
        <div className="flex w-max min-w-full flex-col items-center gap-4">
          {Array.from({ length: doc.doc.numPages }, (_, index) => (
            <Page
              key={index}
              doc={doc.doc}
              number={index + 1}
              size={doc.first}
              scale={scale}
              maxWidth={maxWidth}
              scroller={scroller}
            />
          ))}
        </div>
      )}
    </div>
  )
}
