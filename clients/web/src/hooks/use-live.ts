import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
} from "react"

import { api } from "@/lib/api"

type LiveState = "connecting" | "live" | "retrying"

// The wait for ICE candidates before sending the offer anyway, and before retrying a failed connection.
const GATHER_MS = 3000
const RETRY_MS = 3000

function onVisibility(change: () => void) {
  document.addEventListener("visibilitychange", change)
  return () => document.removeEventListener("visibilitychange", change)
}

const pageVisible = () => document.visibilityState === "visible"

/** All candidates go in one offer (no trickle ICE). */
function gathered(peer: RTCPeerConnection) {
  return new Promise<void>((resolve) => {
    const done = () => {
      if (peer.iceGatheringState !== "complete") return
      peer.removeEventListener("icegatheringstatechange", done)
      resolve()
    }
    peer.addEventListener("icegatheringstatechange", done)
    done()
    window.setTimeout(resolve, GATHER_MS)
  })
}

export type LiveInput =
  | { type: "move"; x: number; y: number }
  | { type: "button"; button: "left" | "middle" | "right"; down: boolean }
  | {
      type: "wheel"
      direction: "up" | "down" | "left" | "right"
      x: number
      y: number
    }
  | { type: "key"; key: string; down: boolean }
  | { type: "text"; text: string }

/** In screen pixels. */
export type ScreenPoint = { x: number; y: number }

/**
 * The desktop over WebRTC: video plus an input channel (applied only while the user has control) that also reports
 * the agent's pointer, which captures leave out. Reconnects on drops; closes while the page is hidden, so no unseen
 * video is encoded. `iceServers` is null until the status names them; `desktop` is null while none is connected.
 */
export function useLive(
  iceServers: RTCIceServer[] | null,
  desktop: string | null
) {
  const [stream, setStream] = useState<MediaStream | null>(null)
  const [state, setState] = useState<LiveState>("connecting")
  const [attempt, setAttempt] = useState(0)
  // Null while the user has control: the page draws it at their mouse.
  const [pointer, setPointer] = useState<ScreenPoint | null>(null)
  const channel = useRef<RTCDataChannel | null>(null)
  // A new array arrives with every status poll; reconnect only when the servers themselves change.
  const servers = iceServers === null ? null : JSON.stringify(iceServers)
  const visible = useSyncExternalStore(onVisibility, pageVisible)
  // A new computer or a reopened page starts fresh: the last picture is stale.
  const target = visible ? desktop : null
  const [last, setLast] = useState(target)
  if (last !== target) {
    setLast(target)
    setStream(null)
    setPointer(null)
    setState("connecting")
  }

  useEffect(() => {
    if (servers === null || !visible || desktop === null) return
    const on = desktop
    let closed = false
    let timer = 0
    const ice: RTCIceServer[] = JSON.parse(servers)
    // With a TURN server the runtime's addresses can't be reached, so only the relay is offered. The browser's masked
    // (.local) addresses would delay the answer by a second.
    const peer = new RTCPeerConnection({
      iceServers: ice,
      iceTransportPolicy: ice.length ? "relay" : "all",
    })
    const retry = () => {
      if (closed) return
      closed = true
      channel.current = null
      peer.close()
      setState("retrying")
      timer = window.setTimeout(
        () => setAttempt((count) => count + 1),
        RETRY_MS
      )
    }

    peer.addTransceiver("video", { direction: "recvonly" })
    const input = peer.createDataChannel("input")
    channel.current = input
    const ready = () => {
      if (
        !closed &&
        peer.connectionState === "connected" &&
        input.readyState === "open"
      )
        setState("live")
    }
    input.onopen = ready
    input.onclose = retry
    input.onerror = retry
    input.onmessage = (event) => {
      const message = JSON.parse(event.data)
      if (message.type === "pointer")
        setPointer(
          message.point && { x: message.point[0], y: message.point[1] }
        )
    }
    peer.ontrack = (event) => {
      // No buffering: delay on the user's own clicks shows more than an occasional stutter.
      const receiver = event.receiver as RTCRtpReceiver & {
        jitterBufferTarget?: number | null
      }
      if ("jitterBufferTarget" in receiver) receiver.jitterBufferTarget = 0
      setStream(event.streams[0] ?? new MediaStream([event.track]))
    }
    peer.onconnectionstatechange = () => {
      ready()
      if (["failed", "disconnected"].includes(peer.connectionState)) retry()
    }

    async function connect() {
      await peer.setLocalDescription(await peer.createOffer())
      await gathered(peer)
      // Without a candidate (the TURN server is out of reach) the connection would never fail, only hang.
      if (!peer.localDescription!.sdp.includes("a=candidate:"))
        throw new Error("no ICE candidates")
      const answer = await api.live(on, peer.localDescription!.sdp)
      if (!closed) await peer.setRemoteDescription(answer)
    }
    connect().catch(retry)

    return () => {
      closed = true
      window.clearTimeout(timer)
      channel.current = null
      peer.close()
    }
  }, [servers, attempt, visible, desktop])

  const send = useCallback((event: LiveInput) => {
    if (channel.current?.readyState === "open")
      channel.current.send(JSON.stringify(event))
  }, [])

  return { stream, state, send, pointer }
}
