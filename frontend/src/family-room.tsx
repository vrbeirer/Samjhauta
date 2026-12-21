import "./room.css"
import { useCallback, useEffect, useRef, useState } from "react"
import { UsersRound } from "lucide-react"
import { authClient, sideName, type Side } from "./api"
import { Button, ErrorMessage } from "./ui"
import { WeddingStatus } from "./wedding-art"
import { notifySaved } from "./save-notice"

type Room = { present: boolean; link: string | null; support: number; change: number; expires: string }
type Choice = "support" | "change"
type Ballot = { family: Side; number: number; city: string; guests: number; functions: string[]; choice: Choice | null }

export function FamilyRoom({ id, number, partner, responded }: {
  id: string; number: number; partner: string; responded: boolean
}) {
  const [room, setRoom] = useState<Room>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const request = useRef(0)
  const update = useCallback(async (operation = "visit") => {
    if (!authClient) return
    const current = ++request.current
    const { data, error } = await authClient.rpc("family_room", { plan: id, round_no: number, operation })
    if (current !== request.current) return
    setError(error ? "Room updates unavailable. Your decision controls still work." : "")
    setRoom(error ? undefined : data)
  }, [id, number])
  useEffect(() => {
    if (busy) return
    const visit = () => { if (!document.hidden) void update() }
    visit()
    const timer = window.setInterval(visit, 8000)
    document.addEventListener("visibilitychange", visit)
    return () => {
      window.clearInterval(timer)
      document.removeEventListener("visibilitychange", visit)
      request.current++
    }
  }, [update, busy])
  async function change(operation: string) {
    setBusy(true)
    try { await update(operation) }
    finally { setBusy(false) }
  }
  const url = room?.link ? location.origin + "/vote#poll=" + room.link : ""
  return <div className="room-line">
    <span className="presence" data-active={room?.present}>
      {error ? "Room reconnecting" : room?.present ? partner + " is here" : "Live updates on"}
    </span>
    {(!responded || url) && <details className="poll">
      <summary><UsersRound size={17} /> Family vote{url && " · " + (room!.support + room!.change)}</summary>
      <div className="tool-panel stack">
        <h3>Ask your family · Round {number}</h3>
        <p className="caption">Anyone with your link can sign in to vote on the city, guest count and functions. Budgets and notes stay private. Only you see your tally and decide for your side.</p>
        <ErrorMessage error={error} />
        {!url ? <Button disabled={busy || !room} onClick={() => void change("open")}>Create voting link</Button> : <>
          <div className="poll-counts" aria-live="polite">
            <strong>{room!.support} in favour</strong><span>{room!.change} suggest changes</span>
          </div>
          {responded ? <p>Voting closed when you responded.</p> : <>
            <label>Family voting link<input className="control" readOnly value={url} onFocus={e => e.target.select()} /></label>
            <p className="caption">One vote per account. Closes when you respond or on {new Date(room!.expires).toLocaleString()}.</p>
            <div className="button-row">
              <Button onClick={async () => {
                try { await navigator.clipboard.writeText(url); notifySaved("Voting link copied.") }
                catch { document.querySelector<HTMLInputElement>(".poll input")?.focus() }
              }}>Copy voting link</Button>
              <Button variant="outline" disabled={busy} onClick={() => void change("close")}>Revoke link and clear votes</Button>
            </div>
          </>}
        </>}
      </div>
    </details>}
  </div>
}

export const ballotKey = "samjhauta.family-ballot"
export function FamilyBallot() {
  const invitation = sessionStorage.getItem(ballotKey)
  const [ballot, setBallot] = useState<Ballot>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const vote = useCallback(async (answer: Choice | null) => {
    if (!authClient || !invitation) return setError("Open the full voting link from your family.")
    setBusy(true)
    const result = await authClient.rpc("family_ballot", { invitation, answer })
    setBusy(false)
    if (result.error) {
      setBallot(undefined)
      setError("This poll is closed or unavailable. The two negotiators cannot vote here.")
      return
    }
    setError("")
    setBallot(result.data)
    if (answer) notifySaved("Vote saved.")
  }, [invitation])
  useEffect(() => { void vote(null) }, [vote])
  return <section className="card stack family-ballot">
    <h1>Family vote</h1>
    <ErrorMessage error={error} />
    {busy && !ballot && <WeddingStatus label="Loading poll" />}
    {ballot && <>
      <p>{sideName[ballot.family]} · Round {ballot.number}</p>
      <h2>{ballot.city} · {ballot.guests.toLocaleString("en-IN")} guests</h2>
      <p className="wedding-functions">{ballot.functions.join(" · ")}</p>
      <p>Does this plan work for you? Your family sees the total votes. The two negotiators make the final decision.</p>
      <div className="button-row">
        {(["support", "change"] as const).map(choice => <Button key={choice} disabled={busy}
          aria-pressed={ballot.choice === choice} variant={ballot.choice === choice ? "default" : "outline"}
          onClick={() => void vote(choice)}>{choice === "support" ? "Works for me" : "Suggest changes"}</Button>)}
      </div>
      {ballot.choice && <p role="status">Vote recorded. You can change it while the poll is open.</p>}
    </>}
    <a href="/app" onClick={() => sessionStorage.removeItem(ballotKey)}>Go to my plans</a>
  </section>
}
