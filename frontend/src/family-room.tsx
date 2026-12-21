import { tab } from "./browser-state"
import "./room.css"
import { useCallback, useEffect, useRef, useState } from "react"
import { Check, HeartHandshake, UsersRound } from "lucide-react"
import { authClient, sideName, type Side } from "./api"
import { Button, ErrorMessage } from "./ui"
import { WeddingStatus } from "./wedding-art"
import { notifySaved } from "./save-notice"

type Guest = { name: string; email: string; voted: boolean }
type Room = { guests: Guest[]; present: boolean; link: string | null; support: number; change: number; expires: string }
type Choice = "support" | "change"
type Ballot = { inviter?: string; family: Side; number: number; city: string; guests: number; functions: string[]; choice: Choice | null }

export function FamilyRoom({ id, number, partner, responded }: {
  id: string; number: number; partner: string; responded: boolean
}) {
  const [room, setRoom] = useState<Room>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [name, setName] = useState("")
  const [email, setEmail] = useState("")
  const [inviteError, setInviteError] = useState("")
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
  async function change(operation: "invite" | "close") {
    if (!authClient) return
    setBusy(true)
    setInviteError("")
    try {
      const { data, error } = await authClient.rpc("family_room", { plan: id, round_no: number, operation,
        guest_name: name.trim(), guest_email: email.trim() })
      if (error) return setInviteError("Couldn’t update the poll. Use a relative’s email outside the two negotiating accounts and check that this round is open.")
      setRoom(data)
      setName("")
      setEmail("")
      if (operation === "invite") notifySaved("Guest added. Share the voting link.")
    } finally { setBusy(false) }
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
        <p className="caption">Add each relative and share the same link with them. They sign in with the email you enter. No emails are sent automatically.</p>
        <ErrorMessage error={error || inviteError} />
        {!responded && <form className="stack" onSubmit={e => { e.preventDefault(); void change("invite") }}>
          <div className="fields">
            <label>Relative’s name<input className="control" autoComplete="off" required maxLength={64} value={name} onChange={e => setName(e.target.value)}/></label>
            <label>Relative’s email<input className="control" autoComplete="off" type="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)}/></label>
          </div>
          <Button type="submit" disabled={busy || !room || !name.trim() || !email.trim()}>{url ? "Add relative" : "Create voting link"}</Button>
        </form>}
        {room && url && <>
          <div className="poll-counts" aria-live="polite">
            <strong>{room.support} in favour</strong><span>{room.change} suggest changes</span>
          </div>
          {room.guests?.length ? <ul className="guest-list" aria-label="Invited relatives">
            {room.guests.map(guest => <li key={guest.email}>
              <div><strong>{guest.name}</strong><small>{guest.email}</small></div>
              <span data-voted={guest.voted}>{guest.voted ? "Voted" : responded ? "No vote" : "Pending"}</span>
            </li>)}
          </ul> : <p className="caption">This older link has no guest list. Adding a relative restricts access to listed emails.</p>}
          {responded ? <p>Voting closed when you responded.</p> : <>
            <label>Family voting link<input className="control" readOnly value={url} onFocus={e => e.target.select()} /></label>
            <p className="caption">Closes when you respond or on {new Date(room.expires).toLocaleString()}. You see participation and totals. Budgets and notes stay private.</p>
            <div className="button-row">
              <Button onClick={async () => {
                try { await navigator.clipboard.writeText(url); notifySaved("Voting link copied.") }
                catch { document.querySelector<HTMLInputElement>(".poll input[readonly]")?.focus() }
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
  const invitation = tab.getItem(ballotKey)
  const [editing, setEditing] = useState(false)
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
      setError(result.error.message.includes("invited account") ? "Use the email your relative invited. Sign out above to switch accounts." : "This poll is closed or unavailable. Ask your family for a current link.")
      return
    }
    setError("")
    setBallot(result.data)
    if (answer) setEditing(false)
  }, [invitation])
  useEffect(() => { void vote(null) }, [vote])
  const inviter = ballot?.inviter || (ballot ? sideName[ballot.family] : "")
  return <section className="card stack family-ballot">
    <h1>Family vote</h1>
    <ErrorMessage error={error} />
    {busy && !ballot && <WeddingStatus label="Loading poll" />}
    {ballot && (ballot.choice && !editing ? <div className="stack vote-thanks" role="status">
      <Check size={48} aria-hidden="true" />
      <h2>Vote recorded. Thank you!</h2>
      <p>You chose “{ballot.choice === "support" ? "Works for me" : "Suggest changes"}” for round {ballot.number}.</p>
      <p>{inviter} can see that you voted. You can close this window now.</p>
      <Button variant="outline" onClick={() => setEditing(true)}>Change my vote</Button>
    </div> : <>
      <HeartHandshake size={40} aria-hidden="true" />
      <h2>{inviter} invited you to vote</h2>
      <div className="vote-brief">
        <span>{sideName[ballot.family]} · Round {ballot.number}</span>
        <strong>{ballot.city} · {ballot.guests.toLocaleString("en-IN")} guests</strong>
        <span className="wedding-functions">{ballot.functions.join(" · ")}</span>
      </div>
      <p>Does this plan work for you?</p>
      <div className="button-row">
        {(["support", "change"] as const).map(choice => <Button key={choice} disabled={busy}
          aria-pressed={ballot.choice === choice} variant={choice === "support" ? "default" : "outline"}
          onClick={() => void vote(choice)}>{choice === "support" ? "Works for me" : "Suggest changes"}</Button>)}
      </div>
      <p className="caption">Your inviter sees who voted and the totals. The two families make the final decision.</p>
    </>)}
  </section>
}
