import { ArrowDown, ListChecks } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { api, apiUrl, ApiError, message, rupees, sideName, stateName, weddingFunctions, type LiveState, type Negotiation, type Outcome, type Plan, type Round } from "./api"
import { Button, ErrorMessage } from "./ui"

const constraintLabel = { budget: "Contribution limits", functions: "Required functions", guest_count: "Guest count", venue: "Venue and pricing" }

async function* readEvents(response: Response) {
  if (!response.body) throw new Error("The transcript stream is unavailable.")
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ""
  try {
    while (true) {
      const { done, value } = await reader.read()
      if (done) return
      buffer += value
      let boundary: RegExpExecArray | null
      while ((boundary = /\r?\n\r?\n/.exec(buffer)) !== null) {
        const frame = buffer.slice(0, boundary.index)
        buffer = buffer.slice(boundary.index + boundary[0].length)
        const lines = frame.split(/\r?\n/)
        const event = lines.find(line => line.startsWith("event:"))?.slice(6).trim()
        const data = lines.filter(line => line.startsWith("data:")).map(line => line.slice(5).replace(/^ /, "")).join("\n")
        if (event && data) yield { event, data: JSON.parse(data) }
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

function waitToReconnect(delay: number, signal: AbortSignal) {
  if (signal.aborted) return Promise.resolve()
  return new Promise<void>(resolve => {
    const done = () => {
      window.clearTimeout(timer)
      signal.removeEventListener("abort", done)
      resolve()
    }
    const timer = window.setTimeout(done, delay)
    signal.addEventListener("abort", done, { once: true })
  })
}

function PlanDetails({ plan }: { plan: Plan }) {
  return <div className="plan-details">
    <dl className="plan-facts">
      <div><dt>Total</dt><dd>{rupees(plan.total_paise, true)}</dd></div>
      <div><dt>Guests</dt><dd>{plan.guest_count.toLocaleString("en-IN")}</dd></div>
      <div><dt>Venue</dt><dd>{plan.venue_type}</dd></div>
    </dl>
    <dl className="plan-allocation">
      {weddingFunctions.map(item => {
        const amount = plan.allocations_paise[item]
        return amount === undefined ? null : <div className="function-allocation" key={item}><dt>{item}</dt><dd>{rupees(amount, true)}</dd></div>
      })}
      <div><dt>{sideName.dulhan}</dt><dd>{rupees(plan.dulhan_contribution_paise, true)}</dd></div>
      <div><dt>{sideName.dulha}</dt><dd>{rupees(plan.dulha_contribution_paise, true)}</dd></div>
    </dl>
    {plan.cost_basis === "venue_rental" && <p className="caption">These figures cover published venue rental.</p>}
  </div>
}

export function Transcript({ negotiation, token, navigate, onUnavailable }: {
  negotiation: Negotiation
  token: string
  navigate: (path: string) => void
  onUnavailable: () => void
}) {
  const id = negotiation.id
  const [progress, setProgress] = useState<LiveState>({ ...negotiation, round_number: null })
  const [rounds, setRounds] = useState<Round[]>([])
  const [outcome, setOutcome] = useState<Outcome | null>(null)
  const [connection, setConnection] = useState<"connecting" | "connected" | "reconnecting" | "closed">("connecting")
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const cursor = useRef(0)
  const terminal = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    async function connect() {
      let delay = 1000
      while (!signal.aborted && !terminal.current) {
        try {
          const headers: Record<string, string> = { Authorization: `Bearer ${token}`, Accept: "text/event-stream" }
          if (cursor.current) headers["Last-Event-ID"] = String(cursor.current)
          const response = await fetch(apiUrl(`/negotiations/${id}/events`), { headers, signal, cache: "no-store" })
          if ([401, 403, 404].includes(response.status)) {
            setConnection("closed")
            setRounds([])
            setOutcome(null)
            onUnavailable()
            return
          }
          if (!response.ok) throw new Error("The transcript stream is unavailable.")
          let exhausted = false
          for await (const item of readEvents(response)) {
            if (signal.aborted) return
            setConnection("connected")
            delay = 1000
            if (item.event === "state") {
              const state = item.data as LiveState
              exhausted = state.run_budget_exhausted
              setProgress(state)
            } else if (item.event === "round") {
              const round = item.data as Round
              if (round.round_number > cursor.current) {
                cursor.current = round.round_number
                setRounds(current => [...current, round])
              }
            } else if (item.event === "outcome") {
              terminal.current = true
              setOutcome(item.data as Outcome)
              return
            }
          }
          if (exhausted) return
        } catch {
          if (signal.aborted) return
        }
        if (signal.aborted) return
        setConnection("reconnecting")
        await waitToReconnect(delay, signal)
        delay = Math.min(delay * 2, 8000)
      }
    }
    void connect()
    return () => controller.abort()
  }, [id, token, onUnavailable])

  async function requestAction(action: "start" | "attempts") {
    setBusy(true)
    setError("")
    try {
      const result = await api<{ negotiation_id?: string }>(token, `/negotiations/${id}/${action}`, { method: "POST" })
      if (result.negotiation_id) navigate(`/negotiations/${result.negotiation_id}`)
      else if (action === "start") setProgress(current => ({ ...current, run_retryable: false }))
    } catch (error) {
      setError(error instanceof ApiError && error.status === 429
        ? action === "attempts" ? "You’ve reached today’s negotiation creation limit."
          : "You’ve reached the hourly request limit. Try again later."
        : message(error))
    } finally {
      setBusy(false)
    }
  }

  if (connection === "closed") return <ErrorMessage error="The transcript is unavailable. Sign in again or return to your negotiations." />

  const current = progress.round_number ?? 1
  const running = !progress.run_budget_exhausted && !progress.run_retryable &&
    progress.state !== "ACCEPTED" && progress.state !== "FLAGGED_GAP"
  return <section className="transcript" aria-labelledby="transcript-title">
    <header className="card stack live-progress">
      <div className="section-heading">
        <ListChecks size={22} aria-hidden="true" />
        <h2 id="transcript-title">Negotiation transcript</h2>
      </div>
      <div role="status" aria-live="polite">
        {connection === "reconnecting" ? "Reconnecting to the transcript…" :
          progress.run_budget_exhausted ? "This negotiation reached its model usage limit." :
          progress.run_retryable ? "This step is waiting to retry." :
          progress.state === "NEGOTIATING" ? `Round ${current} is in progress` :
          progress.state === "VENDOR_GROUNDING" ? "Waiting for price checks" :
          outcome?.state === "FLAGGED_GAP" && !rounds.length ? "Full venue quote unavailable" : stateName[progress.state]}
      </div>
      {running && <p className="muted">{progress.state === "NEGOTIATING"
        ? "Each round shows a proposed plan and how the families responded. The outcome appears here when the negotiation ends."
        : "The negotiation needs venue prices before it can propose a plan. The outcome will appear here when the negotiation ends."}</p>}
      {progress.run_retryable && !outcome && <Button type="button" variant="outline" disabled={busy} onClick={() => void requestAction("start")}>Retry negotiation</Button>}
      <ErrorMessage error={error} />
      <a className="transcript-jump" href="#family-submissions">Compare family submissions <ArrowDown size={16} aria-hidden="true" /></a>
    </header>
    {outcome && <article className="card stack final-outcome">
      <h2>{outcome.state === "ACCEPTED" ? "Agreed wedding plan" : rounds.length ? "What kept the plans apart" : "Full venue quote unavailable"}</h2>
      {outcome.state === "ACCEPTED" ? <PlanDetails plan={outcome.outcome} /> : <>
        <p>{outcome.outcome.explanation}</p>
        {!rounds.length && negotiation.venue_reference && <div className="notice stack">
          <h3>Published catering rates at {negotiation.venue_reference.name}</h3>
          <p>From ₹{rupees(negotiation.venue_reference.vegetarian_paise, true)} per vegetarian plate and ₹{rupees(negotiation.venue_reference.non_vegetarian_paise, true)} per non-vegetarian plate, before taxes.</p>
          <p>Ask the hotel for a written quote covering the hall, functions, dates, and guest count.</p>
          <a className="transcript-jump" href={negotiation.venue_reference.source} target="_blank" rel="noreferrer">View published rates</a>
        </div>}
        <ul className="constraint-list">{outcome.outcome.conflicting_constraints.map(item => <li key={item}>{constraintLabel[item]}</li>)}</ul>
        {rounds.length ? <>
          <p className="muted">A fresh attempt lets each side review and edit its last submission. This transcript stays available.</p>
          <Button type="button" disabled={busy} onClick={() => void requestAction("attempts")}>{busy ? "Opening attempt…" : "Start a fresh attempt"}</Button>
        </> : <Button type="button" variant="outline" onClick={() => navigate("/app")}>Back to your negotiations</Button>}
      </>}
    </article>}
    {rounds.length > 0 && <ol className="transcript-rounds">
      {rounds.map(round => <li key={round.round_number} className="card stack transcript-round">
        <h3>Round {round.round_number}</h3>
        <PlanDetails plan={round.proposal} />
        <div className="round-reactions">
          {(["dulhan", "dulha"] as const).map(side => <div key={side}>
            <h4>{sideName[side]} <span>· {round.side_reactions[side].accepted ? "Accepted" : "Raised concerns"}</span></h4>
            <p>{round.side_reactions[side].reason}</p>
          </div>)}
        </div>
        <div className="mediator-note"><h4>Mediator’s note</h4><p>{round.mediator_note}</p></div>
      </li>)}
    </ol>}
  </section>
}
