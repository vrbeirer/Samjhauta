import { ArrowDown, Check, CircleAlert, ClipboardList, LoaderCircle } from "lucide-react"
import { useEffect, useRef, useState } from "react"
import { api, apiUrl, ApiError, message, rupees, participantName, weddingFunctions, type LiveState, type Negotiation, type Outcome, type Plan, type Round } from "./api"
import { ProvisionalPlan } from "./provisional-plan"
import { PlanCelebration, ResultActions } from "./result-actions"
import { Button, ErrorMessage } from "./ui"

const constraintLabel = { budget: "Contribution limits", functions: "Required functions", guest_count: "Guest count", venue: "Venue and pricing" }
type Snapshot = { progress: LiveState; rounds: Round[]; outcome: Outcome | null }

function isVerifiedFit(outcome: Outcome | null) {
  return outcome?.state === "ACCEPTED" && outcome.result_facts?.kind === "fit" &&
    outcome.result_facts.pricing === "verified" && outcome.result_facts.quotes.length > 0
}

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
  return <p className="caption">This estimate uses {bookings} {bookings === 1 ? "hall booking" : "separate hall bookings"} at published rates. Availability, taxes, catering, décor, photography, and transport are separate.</p>
}

function RoundCard({ round, previous, negotiation, accepted, reveal }: { round: Round; previous?: Round; negotiation: Negotiation; accepted: boolean; reveal: boolean }) {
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
  return <li className="card stack transcript-round" data-reveal={reveal || undefined}>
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

function NegotiationProgress({ progress, reconnecting }: { progress: LiveState; reconnecting: boolean }) {
  const queued = progress.execution?.status === "queued"
  const running = progress.execution?.status === "running"
  const comparing = progress.state === "NEGOTIATING"
  const checking = progress.state === "VENDOR_GROUNDING"
  const openingResult = progress.state === "ACCEPTED" || progress.state === "FLAGGED_GAP"
  const title = reconnecting ? "Reconnecting…"
    : openingResult ? "Opening your result…"
    : queued ? "Queued for review"
    : comparing ? `Reviewing plans · Round ${progress.round_number ?? 1}`
    : checking ? "Checking venue prices" : "Getting both submissions ready"
  const description = reconnecting ? "We’ll keep trying. Your submissions and any completed rounds are saved."
    : openingResult ? "Loading the saved outcome and any completed rounds."
    : queued ? progress.execution?.retry_at
      ? `Your next automatic retry is scheduled for ${new Date(progress.execution.retry_at).toLocaleTimeString("en-IN", { hour: "numeric", minute: "2-digit" })}.`
      : "Both submissions are saved. If the service was idle, waking it can take about a minute."
    : comparing ? "Each proposal will appear below as soon as it’s ready."
    : checking ? "Comparing guest ranges, then checking published prices if the ranges overlap."
    : "Both submissions are saved. This page updates automatically."

  return <div className="card stack negotiation-progress">
    <div className="progress-heading">
      <span className="result-symbol"><LoaderCircle className="working-icon" size={24} aria-hidden="true" /></span>
      <div><h2 aria-live="polite">{title}</h2><p className="muted">{description}</p></div>
    </div>
    {running && !openingResult && <ol className="negotiation-steps" aria-label="Negotiation progress">
      <li data-complete="true"><Check size={16} aria-hidden="true" /> Both families submitted</li>
      <li data-complete={comparing ? "true" : undefined} aria-current={checking ? "step" : undefined}>
        {comparing && <Check size={16} aria-hidden="true" />} Check venue prices
      </li>
      <li aria-current={comparing ? "step" : undefined}>Review plans</li>
    </ol>}
    <div className="loading-track" aria-hidden="true" />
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
  const [actionPending, setActionPending] = useState<"start" | "attempts" | null>(null)
  const [streamVersion, setStreamVersion] = useState(0)
  const [revealedRound, setRevealedRound] = useState<number | null>(null)
  const [celebrate, setCelebrate] = useState(false)
  const cursor = useRef(0)
  const terminal = useRef(false)

  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    function setUnavailable() {
      setConnection("closed")
      setRounds([])
      setOutcome(null)
      onUnavailable()
    }
    async function connect() {
      let delay = 1000
      let observedActive = false
      while (!signal.aborted && !terminal.current) {
        try {
          const snapshot = await api<Snapshot>(token, `/negotiations/${id}/snapshot`, { signal })
          if (signal.aborted) return
          setProgress(snapshot.progress)
          setRounds(snapshot.rounds)
          cursor.current = snapshot.rounds.at(-1)?.round_number ?? 0
          if (snapshot.outcome) {
            terminal.current = true
            setCelebrate(observedActive && isVerifiedFit(snapshot.outcome))
            setOutcome(snapshot.outcome)
            return
          }
          observedActive = true
          if (snapshot.progress.execution?.status === "stuck") {
            setConnection("connected")
            await waitToReconnect(8000, signal)
            continue
          }
          const headers: Record<string, string> = { Authorization: `Bearer ${token}`, Accept: "text/event-stream" }
          if (cursor.current) headers["Last-Event-ID"] = String(cursor.current)
          const response = await fetch(apiUrl(`/negotiations/${id}/events`), { headers, signal, cache: "no-store" })
          if ([401, 403, 404].includes(response.status)) {
            setUnavailable()
            return
          }
          if (!response.ok) throw new Error("The transcript stream is unavailable.")
          let stuck = false
          for await (const item of readEvents(response)) {
            if (signal.aborted) return
            setConnection("connected")
            delay = 1000
            if (item.event === "state") {
              const state = item.data as LiveState
              stuck = state.execution?.status === "stuck" || state.run_budget_exhausted
              setProgress(state)
            } else if (item.event === "round") {
              const round = item.data as Round
              if (round.round_number > cursor.current) {
                cursor.current = round.round_number
                setRevealedRound(round.round_number)
                setRounds(current => [...current, round])
              }
            } else if (item.event === "outcome") {
              terminal.current = true
              const result = item.data as Outcome
              setCelebrate(isVerifiedFit(result))
              setOutcome(result)
              return
            }
          }
          if (stuck) {
            await waitToReconnect(8000, signal)
            continue
          }
        } catch (error) {
          if (signal.aborted) return
          if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
            setUnavailable()
            return
          }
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
    setActionPending(action)
    setError("")
    try {
      const result = await api<{ negotiation_id?: string }>(token, `/negotiations/${id}/${action}`, { method: "POST" })
      if (result.negotiation_id) navigate(`/negotiations/${result.negotiation_id}`)
      else if (action === "start") {
        setConnection("connecting")
        setStreamVersion(current => current + 1)
      }
    } catch (error) {
      setError(error instanceof ApiError && error.status === 429
        ? action === "attempts" ? "You’ve reached today’s negotiation creation limit."
          : "You’ve reached the hourly request limit. Try again later."
        : message(error))
    } finally {
      setActionPending(null)
    }
  }

  if (connection === "closed") return <ErrorMessage error="The transcript is unavailable. Sign in again or return to your negotiations." />

  const paused = (progress.execution?.status === "stuck" || progress.run_budget_exhausted || progress.run_retryable) && !outcome
  const canResume = progress.execution?.can_resume ?? progress.run_retryable
  const facts = outcome?.result_facts
  const missingPrices = facts ? facts.kind === "unpriced" : outcome?.state === "FLAGGED_GAP" && !rounds.length &&
    outcome.outcome.conflicting_constraints.length === 1 && outcome.outcome.conflicting_constraints[0] === "venue"
  const accepted = outcome?.state === "ACCEPTED"
  const verifiedFit = isVerifiedFit(outcome)
  const minimumGuests = facts?.minimum_guests ?? Math.max(...negotiation.submissions.map(side => side.minimum_guest_count))
  const maximumGuests = facts?.maximum_guests ?? Math.min(...negotiation.submissions.map(side => side.guest_count))
  const guestGap = outcome?.state === "FLAGGED_GAP" &&
    ((facts && minimumGuests > maximumGuests) || outcome.outcome.explanation === "The guest ranges do not overlap." ||
      (missingPrices && negotiation.submissions.length === 2 && minimumGuests > maximumGuests))
  const resultTitle = accepted ? "Wedding plan found" : guestGap ? "The guest counts don’t overlap"
    : missingPrices ? "Venue prices are unavailable" : "No plan fits both families yet"

  return <section className="transcript" aria-label="Negotiation transcript">
    {outcome ? <article className="card stack final-outcome" data-result={accepted ? "accepted" : "review"}>
      {celebrate && verifiedFit && <PlanCelebration />}
      <header className="progress-heading">
        <span className="result-symbol">{accepted ? <Check size={24} aria-hidden="true" /> : <ClipboardList size={24} aria-hidden="true" />}</span>
        <div>
          <p className="result-label" role="status">{accepted ? "Plan ready" : "Attempt complete"}</p>
          <h2>{resultTitle}</h2>
        </div>
      </header>
      {accepted ? <p>This plan fits both families’ submitted limits. You have a starting point to review together.</p> : missingPrices ? <p>
        {guestGap && <>One family needs at least {minimumGuests.toLocaleString("en-IN")} guests and the other allows at most {maximumGuests.toLocaleString("en-IN")}. </>}
        Samjhauta couldn’t find published venue prices that fit this plan in {negotiation.city}, so this attempt finished without a priced plan.
      </p> : <p>{guestGap
        ? `One family needs at least ${minimumGuests.toLocaleString("en-IN")} guests and the other allows at most ${maximumGuests.toLocaleString("en-IN")}.`
        : outcome.outcome.explanation}</p>}

      {missingPrices && <p className="result-next-step"><strong>Next step</strong> Compare your submissions or revise your choices. You can still review where both families agree.</p>}
      <div className="result-actions">
        {missingPrices && <Button asChild><a href="#planning-summary">See what you can plan <ArrowDown size={16} aria-hidden="true" /></a></Button>}
        {!accepted && <Button type="button" variant={missingPrices ? "outline" : "default"} disabled={actionPending !== null}
          onClick={() => void requestAction("attempts")}>
          {actionPending === "attempts" && <LoaderCircle className="working-icon" size={16} aria-hidden="true" />}
          {actionPending === "attempts" ? "Opening a new attempt…" : "Revise your choices"}
        </Button>}
        <a className="transcript-jump" href="#family-submissions">Compare family submissions <ArrowDown size={16} aria-hidden="true" /></a>
      </div>
      <ErrorMessage error={error} />

      {accepted ? <>
        <PlanDetails plan={outcome.outcome} negotiation={negotiation} />
        {verifiedFit && <p className="caption">The estimate uses the upper end of each published price range.</p>}
        {verifiedFit && <ul className="quote-sources">
          {facts?.quotes.map(quote => <li key={quote.function}>
            <span>{quote.function} · checked {new Date(quote.source_updated_at).toLocaleDateString("en-IN")}</span>
            {quote.source?.startsWith("https://") && <a href={quote.source} target="_blank" rel="noreferrer">Published price source</a>}
          </li>)}
        </ul>}
      </> : missingPrices ?
        <div className="stack result-details" id="planning-summary">
          <h3>What you can plan now</h3>
          <ProvisionalPlan negotiation={negotiation} />
          <p className="muted">If either family changes its choices, this attempt will stay in your history.</p>
        </div> : <div className="stack result-details">
          <div><h3>What needs to change</h3>
            <ul className="constraint-list">{outcome.outcome.conflicting_constraints.map(item => <li key={item}>{constraintLabel[item]}</li>)}</ul></div>
          <p>Review both submissions, then revise your choices in a new attempt. This result stays in your history.</p>
        </div>}
      <ResultActions id={id} token={token} fit={verifiedFit} navigate={navigate} />
    </article> : paused ? <div className="card stack negotiation-progress" data-result="review">
      <div className="progress-heading">
        <span className="result-symbol"><CircleAlert size={24} aria-hidden="true" /></span>
        <div><h2 aria-live="polite">Negotiation paused</h2><p className="muted">Your submissions and any completed rounds are saved. {canResume ? "Resume when you’re ready." : "This attempt has reached its resume limit."}</p></div>
      </div>
      <div className="result-actions">
        {canResume && <Button type="button" variant="outline" disabled={actionPending !== null} onClick={() => void requestAction("start")}>
          {actionPending === "start" && <LoaderCircle className="working-icon" size={16} aria-hidden="true" />}
          {actionPending === "start" ? "Resuming…" : "Resume negotiation"}
        </Button>}
        <a className="transcript-jump" href="#family-submissions">Compare family submissions <ArrowDown size={16} aria-hidden="true" /></a>
      </div>
      <ErrorMessage error={error} />
    </div> : <NegotiationProgress progress={progress} reconnecting={connection === "reconnecting"} />}

    {rounds.length > 0 && <section className="stack" aria-labelledby="round-history-title">
      <h2 id="round-history-title">Negotiation rounds</h2>
      <ol className="transcript-rounds">
        {[...rounds].reverse().map((round, index) => <RoundCard key={round.round_number} round={round}
          previous={rounds[rounds.length - index - 2]} negotiation={negotiation} accepted={index === 0 && accepted}
          reveal={round.round_number === revealedRound} />)}
      </ol>
    </section>}
  </section>
}
