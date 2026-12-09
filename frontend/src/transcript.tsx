import { ArrowDown, ListChecks } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { api, apiUrl, ApiError, message, rupees, participantName, stateName, weddingFunctions, type LiveState, type Negotiation, type Outcome, type Plan, type Round } from "./api"
import { ProvisionalPlan } from "./provisional-plan"
import { Button, ErrorMessage } from "./ui"
import { Flower } from "./wedding-art"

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

function PlanDetails({ plan, negotiation, showFacts = true }: { plan: Plan; negotiation: Negotiation; showFacts?: boolean }) {
  return <div className="plan-details">
    {showFacts && <dl className="plan-facts">
      <div><dt>Total</dt><dd>{rupees(plan.total_paise, true)}</dd></div>
      <div><dt>Guests</dt><dd>{plan.guest_count.toLocaleString("en-IN")}</dd></div>
      <div><dt>Venue</dt><dd>{plan.venue_type}</dd></div>
    </dl>}
    <dl className="plan-allocation">
      {weddingFunctions.map(item => {
        const amount = plan.allocations_paise[item]
        return amount === undefined ? null : <div className="function-allocation" key={item}><dt>{item}</dt><dd>{rupees(amount, true)}</dd></div>
      })}
      <div><dt>{participantName(negotiation, "dulhan")}</dt><dd>{rupees(plan.dulhan_contribution_paise, true)}</dd></div>
      <div><dt>{participantName(negotiation, "dulha")}</dt><dd>{rupees(plan.dulha_contribution_paise, true)}</dd></div>
    </dl>
    {showFacts && <BookingScope plan={plan} />}
  </div>
}

function BookingScope({ plan }: { plan: Plan }) {
  if (plan.cost_basis !== "venue_rental") return null
  const bookings = Object.keys(plan.allocations_paise).length
  return <p className="caption">Venue rental is billed per function ({bookings} {bookings === 1 ? "booking" : "separate bookings"}). The total covers hall hire. Catering, décor, photography, and transport are separate.</p>
}

function RoundCard({ round, previous, negotiation, accepted }: { round: Round; previous?: Round; negotiation: Negotiation; accepted: boolean }) {
  const plan = round.proposal
  const prior = previous?.proposal
  const changes: string[] = []
  if (prior) {
    if (plan.total_paise !== prior.total_paise) changes.push(`total ${rupees(prior.total_paise, true)} to ${rupees(plan.total_paise, true)}`)
    if (plan.guest_count !== prior.guest_count) changes.push(`guests ${prior.guest_count} to ${plan.guest_count}`)
    if (plan.venue_type !== prior.venue_type) changes.push(`venue switched to ${plan.venue_type}`)
    if (weddingFunctions.some(item => (item in plan.allocations_paise) !== (item in prior.allocations_paise))) changes.push("selected functions changed")
  }
  const pooledBudget = negotiation.submissions.reduce((total, side) => total + BigInt(side.budget_paise), 0n)
  const budget = (negotiation.submissions.length === 2 && BigInt(plan.total_paise) > pooledBudget) ||
    negotiation.submissions.some(side => BigInt(plan[`${side.side}_contribution_paise`]) > BigInt(side.budget_paise))
  const guest = negotiation.submissions.some(side => plan.guest_count < side.minimum_guest_count || plan.guest_count > side.guest_count)
  const events = negotiation.submissions.some(side => side.required_functions.some(item => !(item in plan.allocations_paise)))
  const remaining = round.mediator_note === "The guest ranges do not overlap." ? round.mediator_note : accepted ? "None. The plan fits both submissions." : budget ? "Adjust the contribution limits or reduce the proposed cost."
    : guest ? "Find a guest count that fits both families." : events ? "Include all required functions." : "Check the venue pricing for this proposal."
  return <li className="card stack transcript-round">
    <h3 className="round-badge">Round {round.round_number}</h3>
    <dl className="round-summary">
      <div><dt>Proposal</dt><dd>{Object.keys(plan.allocations_paise).length} {Object.keys(plan.allocations_paise).length === 1 ? "function" : "functions"} at {plan.venue_type}.</dd></div>
      <div><dt>Changed since last round</dt><dd>{prior ? changes.join(" · ") || "The proposed terms stayed the same." : "Initial proposal"}</dd></div>
      <div><dt>Remaining issue</dt><dd>{remaining}</dd></div>
    </dl>
    <dl className="plan-facts"><div><dt>Total</dt><dd>{rupees(plan.total_paise, true)}</dd></div><div><dt>Guests</dt><dd>{plan.guest_count.toLocaleString("en-IN")}</dd></div><div><dt>Venue</dt><dd>{plan.venue_type}</dd></div></dl>
    <details className="round-costs"><summary>View cost breakdown</summary><PlanDetails plan={plan} negotiation={negotiation} showFacts={false} /></details>
    <BookingScope plan={plan} />
  </li>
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
  const [streamVersion, setStreamVersion] = useState(0)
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
  }, [id, token, onUnavailable, streamVersion])

  async function requestAction(action: "start" | "attempts") {
    setBusy(true)
    setError("")
    try {
      const result = await api<{ negotiation_id?: string }>(token, `/negotiations/${id}/${action}`, { method: "POST" })
      if (result.negotiation_id) navigate(`/negotiations/${result.negotiation_id}`)
      else if (action === "start") {
        setProgress(current => ({ ...current, run_retryable: false, run_budget_exhausted: false }))
        setConnection("connecting")
        setStreamVersion(current => current + 1)
      }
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
  const provisional = outcome?.state === "FLAGGED_GAP" && !rounds.length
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
          progress.run_budget_exhausted || progress.run_retryable ? "We couldn’t continue the negotiation right now." :
          progress.state === "NEGOTIATING" ? `Round ${current} is in progress` :
          progress.state === "VENDOR_GROUNDING" ? "Waiting for price checks" :
          provisional ? "Provisional terms ready · full quote pending" : stateName[progress.state]}
      </div>
      {running && <p className="progress-caption muted"><Flower />{progress.state === "NEGOTIATING"
        ? "We’ll post each proposal here as soon as it’s ready."
        : "We’re checking venue prices for your selected functions."}</p>}
      {progress.run_retryable && progress.run_budget_exhausted && !outcome && <div className="stack">
        <p className="muted">Your submissions and completed rounds are saved. You can try again from the last completed step.</p>
        <Button type="button" variant="outline" disabled={busy} onClick={() => void requestAction("start")}>Resume negotiation</Button>
      </div>}
      {progress.run_retryable && !progress.run_budget_exhausted && !outcome &&
        <p className="muted">Your submissions are saved. You can return to this plan from your negotiation history.</p>}
      <ErrorMessage error={error} />
      <a className="transcript-jump" href="#family-submissions">Compare family submissions <ArrowDown size={16} aria-hidden="true" /></a>
    </header>
    {outcome && <article className="card stack final-outcome">
      <h2>{outcome.state === "ACCEPTED" ? "Agreed wedding plan" : provisional ? "Provisional negotiation" : "What kept the plans apart"}</h2>
      {outcome.state === "ACCEPTED" ? <PlanDetails plan={outcome.outcome} negotiation={negotiation} /> : provisional ? <>
        <p>Here’s a starting proposal based on both submissions. A complete quote for the hall and requested functions is still needed to check affordability and run the priced negotiation rounds.</p>
        <ProvisionalPlan negotiation={negotiation} />
        <p className="muted">If either family wants to revise its limits or preferences, start a fresh attempt. Both families can review their previous answers before submitting again.</p>
        <Button type="button" variant="outline" disabled={busy} onClick={() => void requestAction("attempts")}>{busy ? "Opening attempt…" : "Revise the proposal"}</Button>
      </> : <>
        <p>{outcome.outcome.explanation === "The guest ranges do not overlap." ? outcome.outcome.explanation : "Review the unresolved items before starting a revised proposal."}</p>
        <ul className="constraint-list">{outcome.outcome.conflicting_constraints.map(item => <li key={item}>{constraintLabel[item]}</li>)}</ul>
        <p className="muted">A fresh attempt lets each side review and edit its last submission. This transcript stays available.</p>
        <Button type="button" disabled={busy} onClick={() => void requestAction("attempts")}>{busy ? "Opening attempt…" : "Start a fresh attempt"}</Button>
      </>}
    </article>}
    {rounds.length > 0 && <ol className="transcript-rounds">
      {[...rounds].reverse().map((round, index) => <RoundCard key={round.round_number} round={round}
        previous={rounds[rounds.length - index - 2]} negotiation={negotiation} accepted={index === 0 && outcome?.state === "ACCEPTED"} />)}
    </ol>}
  </section>
}
