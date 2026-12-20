import { ArrowLeft, ArrowRight, Check, Clipboard, ClipboardCheck, Handshake, Link2, LockKeyhole, MapPin, Plus, RefreshCw } from "lucide-react"
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react"
import { ApiError, api, apiResponse, pdfFilename, executionName, message, otherSide, participantName, resultName, sideName, stateName, type Invite, type InvitePreview, type Negotiation, type Side, type Submission, type SubmissionInput, type Summary } from "./api"
import { SubmissionForm, SubmissionSummary } from "./submission"
import { Transcript } from "./transcript"
import { WeddingNegotiation } from "./wedding-negotiation"
import { Button, ErrorMessage, Input } from "./ui"
import { LoadingLogo, WeddingAvatar, WeddingStatus, familyPortrait } from "./wedding-art"

function needsYou(item: Summary) {
  return (item.state === "CREATED" && !item.submitted) ||
    (item.state === "NEGOTIATING" && Boolean(item.round_number) && !item.responded) ||
    item.execution?.status === "stuck"
}

function planStatus(item: Summary) {
  const partner = item.member_names?.[otherSide[item.side]] || "the other family"
  if (item.state === "CREATED") return item.submitted ? "Waiting for " + partner : "Your turn · Set your preferences"
  if (item.execution?.status === "stuck") return "Planning paused · Review next steps"
  if (item.state === "NEGOTIATING" && item.round_number && item.execution?.status === "waiting") {
    return "Round " + item.round_number + " · " + (item.responded ? "Waiting for " + partner : "Your turn to respond")
  }
  if (item.decision_version === 3) {
    if (item.state === "ACCEPTED") return "Confirmed by both families"
    if (item.state === "FLAGGED_GAP") return "No agreement after four rounds"
    if (item.state === "NEGOTIATING" && item.execution?.status === "waiting") return "Open to review responses"
  }
  if (item.result_kind) return resultName[item.result_kind]
  if (item.execution && item.execution.status !== "done") return executionName[item.execution.status]
  return stateName[item.state]
}

export function Dashboard({ token, userId, navigate, historyOnly = false, profileName, preferredSide }: { token: string; userId: string; navigate: (path: string) => void; historyOnly?: boolean; profileName?: string; preferredSide?: Side | "" }) {
  const [items, setItems] = useState<Summary[]>([])
  const [cursor, setCursor] = useState<string | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState("")
  const [createError, setCreateError] = useState("")
  const [creating, setCreating] = useState(false)
  const [side, setSide] = useState<Side | "">(preferredSide ?? "")
  const pending = useRef<{ body: string; key: string } | null>(null)
  const introKey = `samjhauta.intro.${userId}`
  const [showIntro, setShowIntro] = useState(() => localStorage.getItem(introKey) !== "dismissed")

  const load = useCallback(async (cursor: string | null, signal?: AbortSignal) => {
    setError("")
    setLoading(true)
    try {
      const page = await api<{ items: Summary[]; next_cursor: string | null }>(token,
        cursor ? `/negotiations?cursor=${cursor}` : "/negotiations", { signal })
      if (signal?.aborted) return
      setItems(current => cursor ? [...current, ...page.items] : page.items)
      setCursor(page.next_cursor)
    } catch (error) {
      if (!signal?.aborted) setError(message(error))
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [token])

  useEffect(() => {
    const controller = new AbortController()
    void load(null, controller.signal)
    return () => controller.abort()
  }, [load])

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setCreateError("")
    const fields = new FormData(event.currentTarget)
    const city = String(fields.get("city")).trim()
    if (!city) return setCreateError("Enter a starting city.")
    const hostName = String(fields.get("host_name")).trim()
    if (!hostName || !side) return setCreateError("Enter your name and choose your family’s side.")
    const body = JSON.stringify({ city, side, host_name: hostName })
    if (pending.current?.body !== body) pending.current = { body, key: crypto.randomUUID() }
    setCreating(true)
    try {
      const result = await api<{ negotiation: { id: string } }>(token, "/negotiations", {
        method: "POST", body, headers: { "Idempotency-Key": pending.current.key },
      })
      navigate(`/negotiations/${result.negotiation.id}`)
    } catch (error) {
      setCreateError(message(error))
    } finally {
      setCreating(false)
    }
  }

  const savedName = items.map(item => item.member_names?.[item.side]).find(Boolean)
  const firstName = (profileName?.trim() || savedName)?.split(" ")[0]
  const active = items.filter(item => item.state !== "ACCEPTED" && item.state !== "FLAGGED_GAP")
  const next = active.find(needsYou) ?? active[0]
  const ordered = historyOnly ? items : [...items].sort((a, b) => Number(needsYou(b)) - Number(needsYou(a)))
  return <>
    <div className="page-heading">
      <p className="eyebrow"><LockKeyhole size={15} aria-hidden="true" /> Private workspace</p>
      <h1>{historyOnly ? "Negotiation history" : firstName ? "Welcome, " + firstName : "Your wedding plans"}</h1>
      <p className="muted">{historyOnly ? "See the plans you started or joined, and reopen their transcripts." : next ? "Here’s where you left off." : "Start a new plan or open the invitation your family sent."}</p>
    </div>
    {!historyOnly && next && <a className="dashboard-next" href={"/negotiations/" + next.id}>
      <div><span>{planStatus(next)}</span>
        <h2>{next.member_names?.dulha && next.member_names?.dulhan ? next.member_names.dulha + " & " + next.member_names.dulhan : next.city}</h2>
        <p>{sideName[next.side]} · {next.city}</p>
      </div>
      <strong>{next.state === "CREATED" && !next.submitted ? "Set preferences" : needsYou(next) ? "Review plan" : "View progress"} <ArrowRight size={17} /></strong>
    </a>}
    {!historyOnly && showIntro && !loading && !items.length && <section className="card stack dashboard-intro" aria-labelledby="first-plan">
      <h2 id="first-plan">Your first wedding plan</h2>
      <ol>
        <li>Invite the other family.</li>
        <li>Set your budget privately.</li>
        <li>Review and accept a plan together.</li>
      </ol>
      <Button type="button" variant="outline" onClick={() => {
        localStorage.setItem(introKey, "dismissed")
        setShowIntro(false)
      }}>Dismiss walkthrough</Button>
    </section>}
    <div className={historyOnly ? "stack" : "workspace-grid"}>
      <section className="card stack">
        <div className="section-heading"><Handshake size={21} aria-hidden="true" /><h2>Wedding plans</h2></div>
        {loading && !items.length && <><WeddingStatus label="Opening your negotiations" /><p className="caption">After a period of inactivity the service can take about a minute to wake up.</p></>}
        <ErrorMessage error={error} />
        {error && <div className="empty-state"><WeddingAvatar portrait={familyPortrait[preferredSide || "dulhan"]} size={64} /><Button type="button" variant="outline" onClick={() => void load(items.length ? cursor : null)}>Try again</Button></div>}
        {!loading && !error && items.length === 0 && <div className="empty-state">
          <div className="empty-portraits"><WeddingAvatar portrait={familyPortrait.dulhan} size={64} /><WeddingAvatar portrait={familyPortrait.dulha} size={64} /></div>
          <h3>Your plans will appear here</h3>
          <p className="muted">Start a plan to get a private invitation link. If the other family already invited you, open their link.</p>
        </div>}
        {items.length > 0 && <ol className="plans-list plans-timeline">
          {ordered.map(item => <li key={item.id}>
            <a href={`/negotiations/${item.id}`} onClick={event => {
              if (!event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
                event.preventDefault()
                navigate(`/negotiations/${item.id}`)
              }
            }}>
              <div><strong>{item.member_names?.dulha && item.member_names?.dulhan ? item.member_names.dulha + " & " + item.member_names.dulhan : item.city}</strong><span className="timeline-status">{planStatus(item)}</span>
                {item.created_at && <time dateTime={item.created_at}>{new Date(item.created_at).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}</time>}
                <span>{item.member_names?.[otherSide[item.side]] ? item.city : "Open invitation details"}</span></div>
              <ArrowRight size={18} aria-hidden="true" />
            </a>
          </li>)}
        </ol>}
        {cursor && !error && <Button type="button" variant="outline" disabled={loading} onClick={() => void load(cursor)}>{loading && <LoadingLogo />}Load more</Button>}
      </section>
      {!historyOnly && <form className="card stack" onSubmit={create}>
        <div className="section-heading"><Plus size={21} aria-hidden="true" /><h2>Start a wedding plan</h2></div>
        <label>Your name<Input name="host_name" autoComplete="name" defaultValue={profileName} required maxLength={80} /></label>
        <label>Wedding city<Input name="city" required maxLength={120} placeholder="For example, Mumbai" /></label>
        <p className="caption">This is a starting city. Each family can choose its own preference when submitting.</p>
        <label>Your side
          <select className="control" name="side" required value={side} onChange={event => setSide(event.target.value === "dulha" || event.target.value === "dulhan" ? event.target.value : "")}>
            <option value="" disabled>Choose your side</option>
            <option value="dulhan">{sideName.dulhan}</option>
            <option value="dulha">{sideName.dulha}</option>
          </select>
        </label>
        {side && <p className="notice" aria-live="polite">You’ll join <strong>{sideName[side]}</strong>. Your link invites <strong>{sideName[side === "dulha" ? "dulhan" : "dulha"]}</strong>.</p>}
        <ErrorMessage error={createError} />
        <Button type="submit" disabled={creating}>{creating ? "Creating…" : "Create plan & invite family"} <ArrowRight size={16} aria-hidden="true" /></Button>
      </form>}
    </div>
  </>
}

const inviteStatus = {
  redeemed: "The other family has joined.",
  revoked: "You revoked this invitation.",
  expired: "This invitation has expired.",
  unavailable: "There is no invitation for this negotiation.",
}

function Invitation({ token, id, side, refreshVersion }: { token: string; id: string; side: Side; refreshVersion: number }) {
  const [invite, setInvite] = useState<Invite | null>(null)
  const [error, setError] = useState("")
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [copied, setCopied] = useState(false)
  const path = `/negotiations/${id}/invite`
  const load = useCallback(async (signal?: AbortSignal) => {
    try {
      const result = await api<Invite>(token, path, { signal })
      if (!signal?.aborted) setInvite(result)
    } catch (error) {
      if (!signal?.aborted) setError(message(error))
    }
  }, [token, path])

  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    return () => controller.abort()
  }, [load, refreshVersion])

  const link = invite?.status === "active" && invite.token
    ? `${location.origin}/join#token=${invite.token}` : null

  async function revoke() {
    setBusy(true)
    setError("")
    try {
      await api<void>(token, `${path}/revoke`, { method: "POST", body: JSON.stringify({ confirmed: true }) })
      setConfirm(false)
      setCopied(false)
      await load()
    } catch (error) {
      setError(message(error))
      await load()
    } finally {
      setBusy(false)
    }
  }

  return <aside className="card stack invite-card">
    <div className="section-heading"><Link2 size={20} aria-hidden="true" /><h2>Invite {sideName[side === "dulha" ? "dulhan" : "dulha"]}</h2></div>
    <ErrorMessage error={error} />
    {error && !invite && <Button type="button" variant="outline" onClick={() => { setError(""); void load() }}>Try again</Button>}
    {!invite && !error && <WeddingStatus label="Loading invitation" />}
    {invite && invite.status !== "active" && <p className="muted">{inviteStatus[invite.status]}</p>}
    {link && <>
      <p className="muted">Share this link privately with the other family. It can be used once.</p>
      <label>Invitation link<Input readOnly value={link} onFocus={event => event.currentTarget.select()} /></label>
      {invite?.expires_at && <p className="caption">Expires {new Date(invite.expires_at).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Kolkata" })} IST</p>}
      <div className="button-row">
        <Button type="button" variant="outline" onClick={async () => {
          try {
            await navigator.clipboard.writeText(link)
            setCopied(true)
          } catch {
            setError("Select the invitation link and copy it manually.")
          }
        }}>{copied ? <ClipboardCheck size={17} /> : <Clipboard size={17} />} {copied ? "Copied" : "Copy link"}</Button>
        {!confirm && <Button type="button" variant="ghost" onClick={() => setConfirm(true)}>Revoke link</Button>}
      </div>
      {confirm && <div className="notice stack">
        <p>Revoke this invitation? The other family will no longer be able to use this link.</p>
        <div className="button-row">
          <Button type="button" disabled={busy} onClick={revoke}>{busy && <LoadingLogo />}{busy ? "Revoking…" : "Confirm revoke"}</Button>
          <Button type="button" variant="outline" disabled={busy} onClick={() => setConfirm(false)}>Keep link</Button>
        </div>
      </div>}
    </>}
  </aside>
}

function NegotiationDataActions({ negotiation, token, onDeleted, onUnavailable }: {
  negotiation: Negotiation
  token: string
  onDeleted: () => void
  onUnavailable: () => void
}) {
  const [action, setAction] = useState<"export" | "delete" | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const trigger = useRef<HTMLButtonElement | null>(null)
  const confirmation = useRef<HTMLButtonElement>(null)
  const id = negotiation.id

  useEffect(() => {
    if (action) confirmation.current?.focus()
    else trigger.current?.focus()
  }, [action])

  async function confirm() {
    if (!action || busy) return
    setBusy(true)
    setError("")
    try {
      const response = await apiResponse(token, `/negotiations/${id}/${action}`, {
        method: "POST",
        headers: action === "export" ? { Accept: "application/pdf" } : undefined,
        body: JSON.stringify({ action, negotiation_id: id, confirmed: true }),
      })
      if (action === "delete") {
        onDeleted()
        return
      }
      if (response.headers.get("Content-Type")?.split(";")[0] !== "application/pdf") {
        throw new ApiError(502, "The PDF is unavailable right now. Try again shortly.")
      }
      const download = document.createElement("a")
      const url = URL.createObjectURL(await response.blob())
      download.href = url
      download.download = pdfFilename(response)
      document.body.append(download)
      download.click()
      download.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      setAction(null)
    } catch (error) {
      if (error instanceof ApiError && [401, 403, 404].includes(error.status)) onUnavailable()
      setError(message(error))
    } finally {
      setBusy(false)
    }
  }

  return <section className="card stack negotiation-data" aria-labelledby="negotiation-data-title">
    <h2 id="negotiation-data-title">Plan settings</h2>
    <div className="button-row">
      <Button type="button" variant="outline" disabled={busy} onClick={event => {
        trigger.current = event.currentTarget
        setError("")
        setAction("export")
      }}>Download plan PDF</Button>
      <Button type="button" variant="outline" className="delete-action" disabled={busy} onClick={event => {
        trigger.current = event.currentTarget
        setError("")
        setAction("delete")
      }}>Delete negotiation</Button>
    </div>
    {action && <div className="stack" role="group" aria-labelledby="confirm-data-action-title">
      <h3 id="confirm-data-action-title">{action === "export" ? "Download your wedding negotiation" : "Delete this negotiation for both families"}</h3>
      <p><strong>{negotiation.city}</strong> · <span className="muted">{stateName[negotiation.state]}</span></p>
      <p className="muted">{action === "export"
        ? "Includes your name, original preferences and notes, shared rounds and the latest decision."
        : "Both families will lose access immediately. The invite will stop working and the data will be permanently removed after 30 days."}</p>
      <ErrorMessage error={error} />
      <div className="button-row">
        <Button ref={confirmation} type="button" variant="outline" disabled={busy} onClick={() => setAction(null)}>Cancel</Button>
        <Button type="button" variant={action === "delete" ? "outline" : "default"} className={action === "delete" ? "delete-action" : undefined}
          disabled={busy} onClick={() => void confirm()}>
          {busy && <LoadingLogo />}
          {action === "export" ? (busy ? "Preparing PDF…" : "Download PDF") : (busy ? "Deleting…" : "Confirm deletion")}
        </Button>
      </div>
    </div>}
  </section>
}

export function NegotiationView({ id, sharedRoute, token, userId, navigate }: {
  id: string; sharedRoute: boolean; token: string; userId: string; navigate: (path: string, replace?: boolean) => void
}) {
  const [negotiation, setNegotiation] = useState<Negotiation | null>(null)
  const syncProgress = useCallback((state: Negotiation["state"]) => {
    setNegotiation(current => current && current.state !== state ? { ...current, state } : current)
  }, [])
  const [draft, setDraft] = useState<Submission>()
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(false)
  const [inviteVersion, setInviteVersion] = useState(0)
  const heading = useRef<HTMLHeadingElement>(null)
  const requestVersion = useRef(0)
  const load = useCallback(async (signal?: AbortSignal) => {
    const request = ++requestVersion.current
    try {
      const data = await api<Negotiation>(token, `/negotiations/${id}`, { signal })
      let prior: Submission | undefined
      if (data.state === "CREATED" && data.previous_attempt_id && data.submissions.length === 0) {
        const previous = await api<Negotiation>(token, `/negotiations/${data.previous_attempt_id}`, { signal }).catch(() => null)
        prior = previous?.submissions.find(item => item.side === data.side)
        if (prior && previous?.decision_version === 3) {
          const previousRounds = await api<{ wedding_rounds: { responses: Partial<Record<Side, { revision?: SubmissionInput }>> }[] }>(
            token, `/negotiations/${data.previous_attempt_id}/snapshot`, { signal },
          ).catch(() => null)
          const revised = previousRounds?.wedding_rounds.slice().reverse()
            .find(round => round.responses[data.side]?.revision)?.responses[data.side]?.revision
          if (revised) prior = { ...prior, ...revised }
        }
      }
      if (!signal?.aborted && request === requestVersion.current) {
        setDraft(prior)
        setNegotiation(data)
        setError("")
      }
    } catch (error) {
      if (!signal?.aborted && request === requestVersion.current) {
        if (error instanceof ApiError && [401, 403, 404].includes(error.status)) setNegotiation(null)
        setError(message(error))
      }
    }
  }, [id, token])
  const refresh = async () => {
    setBusy(true)
    await load()
    setInviteVersion(current => current + 1)
    setBusy(false)
  }
  useEffect(() => {
    const controller = new AbortController()
    void load(controller.signal)
    const refreshOnFocus = () => { if (!document.hidden) void load(controller.signal) }
    document.addEventListener("visibilitychange", refreshOnFocus)
    return () => {
      controller.abort()
      document.removeEventListener("visibilitychange", refreshOnFocus)
    }
  }, [load])
  const state = negotiation?.state
  const submitted = negotiation?.submissions.some(item => item.side === negotiation.side)
  const shared = Boolean(state && state !== "CREATED")
  useEffect(() => {
    if (!state || sharedRoute === shared) return
    navigate(`/negotiations/${id}${shared ? "/shared" : ""}`, true)
    if (shared) heading.current?.focus()
  }, [id, navigate, shared, sharedRoute, state])
  useEffect(() => {
    if (state !== "CREATED") return
    const controller = new AbortController()
    const timer = window.setInterval(() => {
      if (!document.hidden) void load(controller.signal)
    }, 8000)
    return () => { window.clearInterval(timer); controller.abort() }
  }, [state, load])

  return <>
    <Button type="button" variant="ghost" className="back-button" onClick={() => navigate("/app")}>
      <ArrowLeft size={16} aria-hidden="true" /> All wedding plans
    </Button>
    <ErrorMessage error={error} />
    {!negotiation && (error
      ? <Button type="button" variant="outline" onClick={refresh} disabled={busy}>Try again</Button>
      : <><WeddingStatus label="Opening this negotiation" /><p className="caption">After a period of inactivity the service can take about a minute to wake up.</p></>)}
    {negotiation && <>
      <div className={`page-heading detail-heading${shared ? " shared-heading" : ""}`}>
        <div>
          <p className="eyebrow"><MapPin size={15} aria-hidden="true" /> {negotiation.decision_version === 3 ? "Starting city · " : ""}{negotiation.city}</p>
          <h1 ref={heading} tabIndex={-1}>{shared ? negotiation.decision_version === 3 ? participantName(negotiation, "dulha") + " & " + participantName(negotiation, "dulhan") : "Your shared negotiation" : participantName(negotiation, negotiation.side)}</h1>
          {negotiation.host_name && !shared && negotiation.host_name !== negotiation.member_names?.[negotiation.side] && <p className="muted">Invitation from <strong>{negotiation.host_name}</strong></p>}
          {!shared && <p className="muted">{submitted
            ? "Your preferences are saved. You can edit them until the other family submits. This page updates automatically."
            : "Set your family’s budget, guest range, and wedding preferences."}</p>}
          {shared && <p className="shared-ready"><Check size={16} aria-hidden="true" /> Both families submitted</p>}
          {negotiation.previous_attempt_id && <a className="prior-attempt-link"
            href={`/negotiations/${negotiation.previous_attempt_id}`}>View previous attempt</a>}
        </div>
        <Button type="button" variant="outline" onClick={refresh} disabled={busy}>{busy ? <LoadingLogo /> : <RefreshCw size={16} aria-hidden="true" />} {busy ? "Refreshing…" : "Refresh status"}</Button>
      </div>
      {!shared && !submitted && negotiation.other_submitted && <p role="status" className="notice turn-notice"><Check size={16} aria-hidden="true" /> The other family has submitted. It’s your turn.</p>}
      {!shared ?
        <div className="workspace-grid">
          <SubmissionForm negotiation={negotiation} token={token} onSaved={load} onRefresh={load} draft={draft} />
          {negotiation.created_by === userId && !negotiation.previous_attempt_id ?
            <Invitation token={token} id={id} side={negotiation.side} refreshVersion={inviteVersion} /> :
            <aside className="card stack"><div className="section-heading"><LockKeyhole size={20} aria-hidden="true" /><h2>Submission privacy</h2></div>
              <p className="muted">Each family sees only their own details until both submissions are saved. Then both submissions become visible and edits close.</p>
            </aside>}
        </div> :
        <div className="shared-workspace">
          {negotiation.decision_version === 3
            ? <WeddingNegotiation onProgress={syncProgress} key={id} negotiation={negotiation} token={token} navigate={navigate} onUnavailable={load} refreshVersion={inviteVersion} />
            : <Transcript negotiation={negotiation} token={token} navigate={navigate} onUnavailable={load} />}
          {negotiation.decision_version === 3
            ? <details className="card round-costs original-submissions"><summary>Original family submissions</summary><FamilySubmissions negotiation={negotiation} /></details>
            : <FamilySubmissions negotiation={negotiation} />}
        </div>}
      <div className="plan-controls">
        <NegotiationDataActions negotiation={negotiation} token={token} onDeleted={() => navigate("/app", true)} onUnavailable={load} />
      </div>
    </>}
  </>
}

function FamilySubmissions({ negotiation }: { negotiation: Negotiation }) {
  return <section className="family-comparison" id="family-submissions" aria-labelledby="family-submissions-title">
    <header>
      <h2 id="family-submissions-title">What each family submitted</h2>
      <p className="muted"><LockKeyhole size={15} aria-hidden="true" /> Both families can view these original answers.</p>
    </header>
    <div className="summary-grid">{(["dulhan", "dulha"] as const).map(side => {
      const submission = negotiation.submissions.find(item => item.side === side)
      return submission && <SubmissionSummary key={side} submission={submission} ownSide={side === negotiation.side} name={participantName(negotiation, side)} />
    })}</div>
  </section>
}

export function JoinView({ inviteToken, invitation, token, email, displayName, onJoined, onDismiss }: {
  inviteToken: string | null; token: string; email?: string
  invitation: InvitePreview | null
  displayName: string
  onJoined: (id: string, side: Side) => void; onDismiss: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [name, setName] = useState(displayName)
  return <section className="card stack join-card">
    <p className="eyebrow"><Link2 size={16} aria-hidden="true" /> Wedding invitation</p>
    <h1>Join the negotiation</h1>
    {invitation?.host_name && <p><strong>{invitation.host_name}</strong> invited you to Samjhauta.</p>}
    {inviteToken ? <p className="muted">You’re signed in as <strong>{email}</strong>. {invitation ? <>This invitation is for <strong>{sideName[invitation.side]}</strong>.</> : "Accept the invitation to join your family’s side."}</p>
      : <p className="muted">Open the complete invitation link sent by the other family.</p>}
    <ErrorMessage error={error} />
    {inviteToken && <label>Your name<Input value={name} onChange={event => setName(event.target.value)} autoComplete="name" maxLength={80} /></label>}
    <div className="button-row">
      {inviteToken && <Button type="button" disabled={busy || !name.trim()} onClick={async () => {
        setBusy(true)
        setError("")
        try {
          const membership = await api<{ negotiation_id: string; side: Side }>(token, "/invites/redeem", {
            method: "POST", body: JSON.stringify({ token: inviteToken, display_name: name.trim() }),
          })
          onJoined(membership.negotiation_id, membership.side)
        } catch (error) {
          setError(error instanceof ApiError && error.status === 404
            ? "This invitation is unavailable for this account. If you created it, sign out and open it with the other family’s account."
            : message(error))
        } finally {
          setBusy(false)
        }
      }}>{busy ? "Joining…" : "Accept invitation"} {busy ? <LoadingLogo /> : <ArrowRight size={16} aria-hidden="true" />}</Button>}
      <Button type="button" variant="outline" disabled={busy} onClick={onDismiss}>Your wedding plans</Button>
    </div>
  </section>
}
