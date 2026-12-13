import { useCallback, useEffect, useRef, useState } from "react"
import { ApiError, api, message, otherSide, participantName, rupees, type LiveState, type Negotiation, type Side, type Submission, type SubmissionInput } from "./api"
import { PlanCelebration, ResultActions } from "./result-actions"
import { SubmissionForm } from "./submission"
import { Button, ErrorMessage } from "./ui"
import { WeddingStatus } from "./wedding-art"

type Cost = {
  category: "venue" | "tax" | "catering" | "decor" | "photography" | "transport"
  amount_paise: number
  provenance: "quoted" | "entered" | "estimated"
  explanation: string
  sources: string[]
  entered_by?: Side | null
  unit_paise?: number | null
  quantity?: number | null
}
type Assessment = {
  concerns: ("budget" | "city" | "venue" | "guests" | "functions")[]
  requested_city: string
  requested_venue: string
  guest_minimum: number
  guest_maximum: number
  required_functions: string[]
  cap_paise: number
  counter?: { city: string; venue: string; guests: number; functions: string[]; share_paise: number } | null
}
type Proposal = {
  city: string
  venue: string
  guests: number
  functions: string[]
  costs: Cost[]
  total_paise: number
  remaining_paise: number
  contributions_paise: Record<Side, number>
  can_confirm: boolean
  blockers: string[]
  assessments: Record<Side, Assessment>
}
type Response = { action: "confirm" | "revise"; revision?: SubmissionInput | null }
type WeddingRound = {
  number: number
  proposal: Proposal
  changes: string[]
  responses: Partial<Record<Side, Response>>
}
type Snapshot = { progress: LiveState; wedding_rounds: WeddingRound[] }

const sides = ["dulhan", "dulha"] as const
const categories = { venue: "Venue", tax: "Tax", catering: "Catering", decor: "Décor", photography: "Photography", transport: "Transport" }
const provenance = { quoted: "Quoted", entered: "Entered by a family", estimated: "Estimated" }
const concernLabels = { budget: "Contribution", city: "City", venue: "Venue", guests: "Guest count", functions: "Required functions" }
const responseNames = { confirm: "Confirmed", revise: "Requested changes" }
const number = (value: number) => value.toLocaleString("en-IN")

function Budget({ proposal, negotiation }: { proposal: Proposal; negotiation: Negotiation }) {
  return <section className="stack wedding-budget" aria-label="Full wedding budget">
    <div className="plan-facts">
      <div><strong>Full wedding estimate</strong><p>{rupees(proposal.total_paise, true)}</p></div>
      <div><strong>{proposal.remaining_paise >= 0 ? "Remaining budget" : "Over budget"}</strong><p>{rupees(Math.abs(proposal.remaining_paise), true)}</p></div>
      <div><strong>{number(proposal.guests)} guests</strong><p>{proposal.venue}, {proposal.city}</p></div>
    </div>
    <p className="caption wedding-functions">Functions: {proposal.functions.join(", ")}</p>
    <ul className="budget-lines">
      {proposal.costs.map(cost => <li key={cost.category}>
        <div>{categories[cost.category]} <small>{provenance[cost.provenance]}{cost.entered_by ? " · " + participantName(negotiation, cost.entered_by) : ""}</small></div>
        <strong>{rupees(cost.amount_paise, true)}</strong>
        <p className="caption">
          {cost.category === "catering" && cost.unit_paise != null && cost.quantity != null &&
            <>{rupees(cost.unit_paise, true)} per guest per meal × {number(cost.quantity)} meals. </>}
          {cost.explanation}
          {cost.sources.filter(source => source.startsWith("https://")).map((source, index) =>
            <a className="transcript-jump" key={source} href={source} target="_blank" rel="noreferrer"> View published rate{cost.sources.length > 1 ? " " + (index + 1) : ""}</a>)}
        </p>
      </li>)}
    </ul>
    <div className="summary-grid">
      {sides.map(side => <div className="notice" key={side}>
        <strong>{participantName(negotiation, side)}</strong>
        <p>{rupees(proposal.contributions_paise[side], true)} contribution</p>
        <p className="caption">Limit {rupees(proposal.assessments[side].cap_paise, true)}</p>
      </div>)}
    </div>
    <p className="caption">Confirm availability, actual taxes and final charges with your vendors.</p>
  </section>
}

function AssessmentCards({ round, negotiation }: { round: WeddingRound; negotiation: Negotiation }) {
  const first = round.proposal.assessments.dulhan
  const second = round.proposal.assessments.dulha
  const differences = [
    first.cap_paise !== second.cap_paise && "contribution limits",
    first.requested_city.toLowerCase() !== second.requested_city.toLowerCase() && "preferred cities",
    first.requested_venue.toLowerCase() !== second.requested_venue.toLowerCase() && "preferred venues",
    (first.guest_minimum !== second.guest_minimum || first.guest_maximum !== second.guest_maximum) && "guest ranges",
    [...first.required_functions].sort().join() !== [...second.required_functions].sort().join() && "required functions",
  ].filter(Boolean)
  return <section className="stack" aria-label="Family positions">
    <h3>Where the families differ</h3>
    <p>{differences.length ? "The submitted terms differ on " + differences.join(", ") + "." : "Both families gave the same terms for these choices."}</p>
    <div className="summary-grid">
      {sides.map(side => {
        const position = round.proposal.assessments[side]
        const response = round.responses[side]
        return <article className="card stack family-assessment" key={side}>
          <h4>{participantName(negotiation, side)}</h4>
          <p className="caption">{response ? responseNames[response.action] : "Response pending"}</p>
          <p>{position.requested_venue}, {position.requested_city}</p>
          <p>{number(position.guest_minimum)}–{number(position.guest_maximum)} guests</p>
          <p>Required: <span className="wedding-functions">{position.required_functions.join(", ") || "None"}</span></p>
          <p>{position.concerns.length ? "Changes this proposal asks of them: " + position.concerns.map(c => concernLabels[c].toLowerCase()).join(", ") + "." : "This proposal fits their submitted choices."}</p>
          {position.counter && <p className="caption">Their agent suggests {position.counter.venue}, {position.counter.city}, for {number(position.counter.guests)} guests and <span className="wedding-functions">{position.counter.functions.join(", ")}</span>. Estimated share {rupees(position.counter.share_paise, true)}.</p>}
        </article>
      })}
    </div>
  </section>
}

export function WeddingNegotiation({ negotiation, token, navigate, onUnavailable, refreshVersion }: {
  negotiation: Negotiation
  token: string
  navigate: (path: string) => void
  onUnavailable: () => void
  refreshVersion: number
}) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null)
  const [loadError, setLoadError] = useState("")
  const [actionError, setActionError] = useState("")
  const [acknowledgedRound, setAcknowledgedRound] = useState<number>()
  const [pending, setPending] = useState(false)
  const [celebrate, setCelebrate] = useState(false)
  const sawActive = useRef(false)
  const requestId = useRef(0)
  const { id, side } = negotiation
  const base = "/negotiations/" + id
  const load = useCallback(async (signal?: AbortSignal) => {
    const started = ++requestId.current
    try {
      const current = await api<Snapshot>(token, base + "/snapshot", { signal })
      if (!signal?.aborted && started === requestId.current) {
        if (current.progress.state === "ACCEPTED" && sawActive.current) {
          setCelebrate(true)
          sawActive.current = false
        } else if (current.progress.state === "NEGOTIATING") {
          sawActive.current = true
        }
        setSnapshot(current)
        setLoadError("")
      }
      return current.progress.state
    } catch (error) {
      if (!signal?.aborted && started === requestId.current) {
        if (error instanceof ApiError && [401, 403, 404].includes(error.status)) {
          setSnapshot(null)
          onUnavailable()
        }
        setLoadError(message(error))
      }
    }
  }, [base, token, onUnavailable])

  useEffect(() => {
    const controller = new AbortController()
    let timer: number
    async function update() {
      const state = !document.hidden ? await load(controller.signal) : undefined
      if (!controller.signal.aborted && state !== "ACCEPTED" && state !== "FLAGGED_GAP") {
        timer = window.setTimeout(() => void update(), 3500)
      }
    }
    const onFocus = () => {
      if (!document.hidden) {
        window.clearTimeout(timer)
        void update()
      }
    }
    void update()
    document.addEventListener("visibilitychange", onFocus)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
      document.removeEventListener("visibilitychange", onFocus)
    }
  }, [load, refreshVersion])

  const rounds = snapshot?.wedding_rounds ?? []
  const latest = rounds.at(-1)
  const state = snapshot?.progress.state
  const settled = state === "ACCEPTED"
  const exhausted = state === "FLAGGED_GAP"
  const done = settled || exhausted
  const ownResponse = latest?.responses[side]
  const otherResponse = latest?.responses[otherSide[side]]
  const waitingForCounter = !done && Boolean(ownResponse && otherResponse)
  const execution = snapshot?.progress.execution ?? negotiation.execution

  async function respond(action: "confirm" | "revise", revision?: SubmissionInput) {
    if (!latest) return
    setPending(true)
    setActionError("")
    try {
      await api(token, base + "/proposal-response", {
        method: "POST",
        body: JSON.stringify({ round_number: latest.number, action, revision, acknowledge_costs: acknowledgedRound === latest.number }),
      })
      await load()
    } catch (error) {
      setActionError(message(error))
      if (error instanceof ApiError && error.status === 409) await load()
    } finally { setPending(false) }
  }

  async function move(action: "start" | "attempts") {
    setPending(true)
    setActionError("")
    try {
      const result = await api<{ negotiation_id?: string }>(token, base + "/" + action, { method: "POST" })
      if (result.negotiation_id) navigate("/negotiations/" + result.negotiation_id)
      else await load()
    } catch (error) { setActionError(message(error)) }
    finally { setPending(false) }
  }

  const original = negotiation.submissions.find(item => item.side === side)
  const lastRevision = rounds.slice().reverse().find(round => round.responses[side]?.revision)?.responses[side]?.revision
  const revision: Submission | undefined = lastRevision && original ? { ...original, ...lastRevision } : original
  const editable = latest && !done && !ownResponse
  return <section className="stack" aria-label="Negotiation rounds">
    <ErrorMessage error={loadError || actionError} />
    {loadError && <Button type="button" variant="outline" onClick={() => void load()}>Refresh proposal</Button>}
    {execution?.status === "stuck" && !done ? <section className="card stack">
      <h2>Proposal paused</h2>
      <p>Your submissions and saved responses are available.</p>
      {execution.can_resume && <Button type="button" disabled={pending} onClick={() => void move("start")}>Resume negotiation</Button>}
    </section> : (!latest || waitingForCounter) && !loadError && <section className="card stack">
      <WeddingStatus label={execution?.status === "queued" ? "Proposal queued" : waitingForCounter ? "Comparing a counterproposal" : "Comparing both families’ terms"} />
      <p className="caption">Both submissions are saved. This page updates when the next proposal is ready.</p>
    </section>}
    {latest && <article className="card stack wedding-proposal final-outcome" key={latest.number}>
      {settled && celebrate && <PlanCelebration />}
      <header className="stack">
        <p className="eyebrow">Round {latest.number} of 4</p>
        <h2>{settled ? "Wedding plan confirmed by both families" : exhausted ? "No agreement after four rounds" : latest.number === 1 ? "First proposal" : "Counterproposal"}</h2>
        {editable && <a className="transcript-jump" href="#proposal-response">Go to your response</a>}
        <ul className="constraint-list">{latest.changes.map(change => <li key={change}>{change}</li>)}</ul>
      </header>
      {latest.proposal.blockers.length > 0 && <div className="notice stack">
        <strong>This proposal needs changes</strong>
        <ul className="constraint-list">{latest.proposal.blockers.map(reason => <li key={reason}>{reason}</li>)}</ul>
      </div>}
      <Budget proposal={latest.proposal} negotiation={negotiation} />
      <AssessmentCards round={latest} negotiation={negotiation} />
      {editable && <section className="stack" id="proposal-response" tabIndex={-1} aria-label="Respond to proposal">
        <h3>Your response to round {latest.number}</h3>
        <p className="caption">{latest.number < 4 ? "If either family requests changes, both review a new proposal." : "This is the final round. If either family requests changes, this attempt closes without agreement."}</p>
        {latest.proposal.can_confirm && <label className="check">
          <input type="checkbox" checked={acknowledgedRound === latest.number} onChange={event => setAcknowledgedRound(event.target.checked ? latest.number : undefined)} />
          I reviewed the full budget, including estimates and my family’s share.
        </label>}
        <div className="result-actions">
          {latest.proposal.can_confirm && <Button type="button" disabled={pending || acknowledgedRound !== latest.number} onClick={() => void respond("confirm")}>Confirm this proposal</Button>}
          <Button type="button" disabled={pending} variant="outline" onClick={() => void respond("revise")}>{latest.number === 4 ? "Request changes and close this attempt" : "Ask for another option"}</Button>
        </div>
        {latest.number < 4 && <details className="round-costs">
          <summary>Edit my terms or add quotes for the next round</summary>
          <fieldset disabled={pending}>
            <SubmissionForm negotiation={negotiation} token={token} revision={revision} onRevision={input => respond("revise", input)} />
          </fieldset>
        </details>}
      </section>}
      {ownResponse && !otherResponse && !done && <p className="notice" role="status">Your response is saved. Waiting for {participantName(negotiation, otherSide[side])}.</p>}
      {exhausted && <Button type="button" disabled={pending} onClick={() => void move("attempts")}>Start a new attempt</Button>}
      {done && <ResultActions id={id} token={token} fit={settled} navigate={navigate} />}
    </article>}
    {rounds.length > 1 && <section className="card stack" aria-label="Earlier proposals">
      <h2>Earlier proposals</h2>
      {rounds.slice(0, -1).reverse().map(round => <details className="round-costs" key={round.number}>
        <summary>Round {round.number} · {round.proposal.city} · {rupees(round.proposal.total_paise, true)}</summary>
        <Budget proposal={round.proposal} negotiation={negotiation} />
        <AssessmentCards round={round} negotiation={negotiation} />
      </details>)}
    </section>}
  </section>
}
