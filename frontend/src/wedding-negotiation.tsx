import { tab } from "./browser-state"
import { comparisonDuration } from "./round-timing"
import { FamilyRoom } from "./family-room"
import { PlanTools } from "./plan-tools"
import { notifySaved } from "./save-notice"
import { useCallback, useEffect, useRef, useState } from "react"
import { ApiError, api, message, otherSide, participantName, rupees, type LiveState, type Negotiation, type Side, type Submission, type SubmissionInput } from "./api"
import { PlanCelebration, ResultActions } from "./result-actions"
import { SubmissionForm } from "./submission"
import { Button, ErrorMessage } from "./ui"
import { familyPortrait, WeddingAvatar, WeddingStatus } from "./wedding-art"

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
export type Proposal = {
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
const responseNames = { confirm: "Accepted", revise: "Requested changes" }
const number = (value: number) => value.toLocaleString("en-IN")

function Budget({ proposal, negotiation }: { proposal: Proposal; negotiation: Negotiation }) {
  return <section className="stack wedding-budget" aria-label="Full wedding budget">
    <p><strong>Full wedding estimate · {rupees(proposal.total_paise, true)}</strong> · {proposal.remaining_paise >= 0 ? "Remaining budget" : "Over budget"} {rupees(Math.abs(proposal.remaining_paise), true)}</p>
    <p>{proposal.venue}, {proposal.city} · {number(proposal.guests)} guests</p>
    <p className="caption wedding-functions">Functions: {proposal.functions.join(", ")}</p>
    <h3>Where the money goes</h3>
    <ul className="budget-lines">
      {proposal.costs.map(cost => <li key={cost.category}>
        <div>{categories[cost.category]} <small>{provenance[cost.provenance]}{cost.entered_by ? " · " + participantName(negotiation, cost.entered_by) : ""}</small></div>
        <strong>{rupees(cost.amount_paise, true)}</strong>
        <div className="cost-meter" aria-hidden="true"><i style={{ width: Math.min(100, cost.amount_paise * 100 / Math.max(1, proposal.total_paise)) + "%" }} /></div>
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
    <h3>{differences.length ? "Where the families differ" : "Where you agree"}</h3>
    <p>{differences.length ? "The submitted terms differ on " + differences.join(", ") + "." : "Both families gave the same terms for these choices."}</p>
    <div className="summary-grid">
      {sides.map(side => {
        const position = round.proposal.assessments[side]
        const response = round.responses[side]
        return <article className="card stack family-assessment" key={side}>
          <h4>{participantName(negotiation, side)}</h4>
          <p className="caption">{response ? responseNames[response.action] : side === negotiation.side ? "Your turn to respond" : "Awaiting their response"}</p>
          <p>{position.requested_venue}, {position.requested_city}</p>
          <p>{number(position.guest_minimum)}–{number(position.guest_maximum)} guests</p>
          <p>Required: <span className="wedding-functions">{position.required_functions.join(", ") || "None"}</span></p>
          <p>{position.concerns.length ? "Compromises on " + position.concerns.map(c => concernLabels[c].toLowerCase()).join(", ") + "." : "This proposal fits their submitted choices."}</p>
          {position.counter && <p className="caption">Their agent suggests {position.counter.venue}, {position.counter.city}, for {number(position.counter.guests)} guests and <span className="wedding-functions">{position.counter.functions.join(", ")}</span>. Estimated share {rupees(position.counter.share_paise, true)}.</p>}
        </article>
      })}
    </div>
  </section>
}

function RoundTrack({ current }: { current: number }) {
  return <ol className="round-track" aria-label="Round progress">
    {[1, 2, 3, 4].map(step => <li key={step} aria-current={step === current ? "step" : undefined}
      className={step < current ? "past" : ""}>Round {step}</li>)}
  </ol>
}

function RoundIntro({ round, negotiation }: {
  round: WeddingRound; negotiation: Negotiation
}) {
  const { assessments } = round.proposal
  const low = Math.max(assessments.dulha.guest_minimum, assessments.dulhan.guest_minimum)
  const high = Math.min(assessments.dulha.guest_maximum, assessments.dulhan.guest_maximum)
  return <section className="card stack round-intro" role="status">
    <RoundTrack current={round.number} />
    <h2>Round {round.number} · Comparing your priorities</h2>
    <div className="decision-pair">{sides.map(side => <div key={side}>
      <strong>{participantName(negotiation, side)}</strong>
      <span>{assessments[side].requested_city} · {rupees(assessments[side].cap_paise, true)} limit</span>
    </div>)}</div>
    <p>{low > high ? "Your guest ranges don’t overlap." : "Shared guest range · " + (low === high ? number(low) : number(low) + "–" + number(high))}</p>
    <WeddingStatus label="Checking costs and limits" />
  </section>
}

function DecisionSummary({ negotiation, round, previous }: {
  negotiation: Negotiation; round: WeddingRound; previous?: WeddingRound
}) {
  const plan = round.proposal
  const delta = previous && plan.total_paise - previous.proposal.total_paise
  return <div className="decision-summary stack">
    <div><p className="caption">Estimated wedding cost</p>
      <strong className="round-total">{rupees(plan.total_paise, true)}</strong>
      {delta !== undefined && <p>{delta === 0 ? "Same total as last round" :
        rupees(Math.abs(delta), true) + (delta < 0 ? " less" : " more") + " than last round"}</p>}
      <p>{plan.venue}, {plan.city} · {number(plan.guests)} guests</p>
      <p className="caption wedding-functions">{plan.functions.join(" · ")}</p>
    </div>
    <div className="decision-pair" aria-live="polite">{sides.map(side => {
      const answer = round.responses[side]
      const share = plan.contributions_paise[side]
      const margin = plan.assessments[side].cap_paise - share
      return <div key={side}>
        <strong className="decision-name"><WeddingAvatar portrait={familyPortrait[side]} size={32} />{participantName(negotiation, side)}{side === negotiation.side && " (you)"}</strong>
        <span>{rupees(share, true)} share</span>
        <small>{margin === 0 ? "At limit" : rupees(Math.abs(margin), true) + (margin > 0 ? " below limit" : " over limit")}</small>
        <b data-choice={answer?.action}>{answer ? responseNames[answer.action] : side === negotiation.side ? "Your turn" : "Awaiting response"}</b>
      </div>
    })}</div>
  </div>
}

export function WeddingNegotiation({ negotiation, token, navigate, onUnavailable, refreshVersion, onProgress }: {
  negotiation: Negotiation
  token: string
  navigate: (path: string) => void
  onUnavailable: () => void
  refreshVersion: number
  onProgress: (state: LiveState["state"]) => void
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
  useEffect(() => {
    if (state) onProgress(state)
  }, [state, onProgress])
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
      notifySaved("Response saved.")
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
  const introKey = "round:" + id + ":" + side + ":" + latest?.number
  const editPanel = useRef<HTMLDetailsElement>(null)
  const [revealed, setRevealed] = useState("")
  const preview = editable && revealed !== introKey &&
    !tab.getItem(introKey)
  const reveal = useCallback(() => {
    tab.setItem(introKey, "seen")
    setRevealed(introKey)
  }, [introKey])
  useEffect(() => {
    if (!preview) return
    const timer = window.setTimeout(reveal, comparisonDuration(latest?.number ?? 1))
    return () => window.clearTimeout(timer)
  }, [preview, reveal, latest?.number])
  const stage = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (latest || waitingForCounter) {
      if (preview || waitingForCounter) stage.current?.focus({ preventScroll: true })
      stage.current?.scrollIntoView({ block: "start" })
    }
  }, [latest?.number, preview, done, ownResponse?.action, waitingForCounter])
  const next = Math.min(4, (latest?.number ?? 0) + 1)
  return <section className="stack" aria-label="Negotiation rounds">
    <div ref={stage} className="round-stage" tabIndex={-1} role="group" aria-label="Proposal progress">
    <ErrorMessage error={loadError || (!editable ? actionError : "")} />
    {loadError && <Button type="button" variant="outline" onClick={() => void load()}>Refresh proposal</Button>}
    {execution?.status === "stuck" && !done ? <section className="card stack">
      <h2>Proposal paused</h2>
      <p>Your submissions and saved responses are available.</p>
      {execution.can_resume && <Button type="button" disabled={pending} onClick={() => void move("start")}>Resume negotiation</Button>}
    </section> : (!latest || waitingForCounter) && !loadError && <section className="card stack">
      <RoundTrack current={next} />
      <h2>Round {next} · Preparing a plan for {participantName(negotiation, "dulha")} and {participantName(negotiation, "dulhan")}</h2>
      <WeddingStatus label={execution?.status === "queued" ? "Proposal queued" : waitingForCounter ? "Comparing a counterproposal" : "Comparing terms"} />
      <p className="caption">Both submissions are saved. This page updates when the next proposal is ready.</p>
    </section>}
    {latest && preview && <RoundIntro round={latest} negotiation={negotiation} />}
    </div>
    {latest && !preview && !waitingForCounter && <article className="card stack wedding-proposal final-outcome" key={latest.number}>
      {settled && celebrate && <PlanCelebration round={latest.number} />}
      <header className="stack" aria-live="polite">
        <RoundTrack current={latest.number} />
        {!done && <FamilyRoom id={id} number={latest.number} responded={Boolean(ownResponse)}
          partner={participantName(negotiation, otherSide[side])} />}
        <h2>{settled ? "Wedding plan confirmed by both families" : exhausted ? "No agreement after four rounds" : latest.number === 1 ? "First proposal" : "Counterproposal"}</h2>
        <DecisionSummary round={latest} previous={rounds.at(-2)} negotiation={negotiation} />
        {settled && <p className="agreed" role="status">✓ {participantName(negotiation, "dulha")} and {participantName(negotiation, "dulhan")} both accepted round {latest.number}.</p>}
        {ownResponse && !otherResponse && !done && <p className="notice" role="status">Your response is saved. Waiting for {participantName(negotiation, otherSide[side])}. This page updates automatically.</p>}
        {done && <ResultActions id={id} token={token} navigate={navigate} />}

      </header>
      {latest.proposal.blockers.length > 0 && <div className="notice stack">
        <strong>This proposal needs changes</strong>
        <ul className="constraint-list">{latest.proposal.blockers.map(reason => <li key={reason}>{reason}</li>)}</ul>
      </div>}
      <div className="proposal-details">
        {!done && <PlanTools terms={negotiation.submissions.map(submission =>
          rounds.slice(0, -1).reverse().find(r => r.responses[submission.side]?.revision)
            ?.responses[submission.side]?.revision ?? submission
        )} plan={latest.proposal} negotiation={negotiation} onDraft={editable && latest.number < 4 ? count => {
          const panel = editPanel.current
          const input = panel?.querySelector<HTMLInputElement>('input[name="guests"]')
          if (!panel || !input) return
          panel.open = true
          input.value = String(count)
          input.dispatchEvent(new Event("input", { bubbles: true }))
          input.focus()
          input.select()
        } : undefined} />}
        <details className="round-costs">
          <summary>Review costs · {rupees(latest.proposal.total_paise, true)}</summary>
          <Budget proposal={latest.proposal} negotiation={negotiation} />
        </details>
        <details className="round-costs">
          <summary>{latest.number > 1 ? "What changed and how your preferences compare" : "Compare family preferences"}</summary>
          {latest.number > 1 && <ul className="constraint-list">{latest.changes.map(change => <li key={change}>{change}</li>)}</ul>}
          <AssessmentCards round={latest} negotiation={negotiation} />
        </details>
      </div>
      {editable && <section id="proposal-response" className="stack response-panel" tabIndex={-1} aria-label="Respond to proposal">
        <h3>Your decision</h3>
        {actionError && <ErrorMessage error={actionError} />}
        <p className="caption">{latest.number < 4 ? "Both families must accept the same proposal." : "This is the final round. If either family requests changes, this attempt closes without agreement."}</p>
        {latest.proposal.can_confirm && <label className="check">
          <input type="checkbox" checked={acknowledgedRound === latest.number} onChange={event => setAcknowledgedRound(event.target.checked ? latest.number : undefined)} />
          I reviewed the full budget and my family’s share.
        </label>}
        <div className="result-actions">
          {latest.proposal.can_confirm && <Button type="button" disabled={pending || acknowledgedRound !== latest.number} onClick={() => void respond("confirm")}>Accept this proposal</Button>}
          <Button type="button" disabled={pending} variant="outline" onClick={() => void respond("revise")}>
            {latest.number < 4 ? "Retry round" : "Close without agreement"}
          </Button>
        </div>
        {latest.number < 4 && <>
          <p className="caption">Retry keeps your terms. The next round starts after both families respond.</p>
          <details ref={editPanel} className="round-costs">
            <summary>Edit my terms or costs</summary>
          <fieldset disabled={pending}>
            <SubmissionForm negotiation={negotiation} token={token} revision={revision} onRevision={input => respond("revise", input)} />
          </fieldset>
          </details>
        </>}
      </section>}

      {exhausted && <Button type="button" disabled={pending} onClick={() => void move("attempts")}>Start a new attempt</Button>}
    </article>}
    {!preview && rounds.length > 0 && <section className="timeline" aria-label="Earlier proposals">
      <details className="round-costs">
        <summary>Decision timeline · {rounds.length} {rounds.length === 1 ? "round" : "rounds"}</summary>
        <ol>{rounds.map((round, index) => {
          const prior = rounds[index - 1]?.proposal
          const plan = round.proposal
          const delta = prior ? plan.total_paise - prior.total_paise : 0
          const agreed = sides.every(s => round.responses[s]?.action === "confirm")
          return <li key={round.number} data-agreed={agreed}>
            <h3>Round {round.number} · {agreed ? "Both accepted" : index === rounds.length - 1 && !waitingForCounter ? done ? "Closed" : "In review" : "Changes requested"}</h3>
            <p>{plan.city} · {plan.guests} guests · {rupees(plan.total_paise, true)}</p>
            {prior && <p className="caption">{delta ? rupees(Math.abs(delta), true) + (delta < 0 ? " less than" : " more than") : "Same cost as"} round {index}. {round.changes.filter(change => !change.startsWith("Full budget changed")).join(" ")}</p>}
            {sides.map(s => <p key={s}>{participantName(negotiation,s)} · {round.responses[s]?.revision ? "Revised terms" : round.responses[s] ? responseNames[round.responses[s]!.action] : "Awaiting response"}</p>)}
            {index < rounds.length-1 && <details><summary>Round {round.number} costs and preferences</summary>
              <Budget proposal={plan} negotiation={negotiation} />
              <AssessmentCards round={round} negotiation={negotiation} />
            </details>}
          </li>
        })}</ol>
      </details>
    </section>}
  </section>
}
