import { familyPortrait, WeddingAvatar } from "./wedding-art"
import { CalendarDays, Check, IndianRupee, LockKeyhole, MapPin, UsersRound } from "lucide-react"
import { useRef, useState, type FormEvent } from "react"
import { ApiError, api, message, paiseFromRupees, rupees, weddingFunctions, type Negotiation, type Submission, type SubmissionInput, type WeddingFunction } from "./api"
import { Button, ErrorMessage, Input } from "./ui"

const titles: Record<WeddingFunction, string> = {
  engagement: "Engagement", sangeet: "Sangeet", wedding: "Wedding", reception: "Reception",
}

export function SubmissionForm({ negotiation, token, onSaved, onRefresh, draft }: {
  negotiation: Negotiation
  token: string
  onSaved: () => Promise<void>
  onRefresh: () => Promise<void>
  draft?: Submission
}) {
  const saved = negotiation.submissions.find(item => item.side === negotiation.side)
  const startingValues = saved ?? draft
  const [selected, setSelected] = useState<WeddingFunction[]>(startingValues?.functions ?? [])
  const [required, setRequired] = useState<WeddingFunction[]>(startingValues?.required_functions ?? [])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const pending = useRef<{ body: string; key: string } | null>(null)

  function choose(value: WeddingFunction, checked: boolean) {
    setSelected(current => checked ? [...current, value] : current.filter(item => item !== value))
    if (!checked) setRequired(current => current.filter(item => item !== value))
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError("")
    setNotice("")
    const fields = new FormData(event.currentTarget)
    const budget = paiseFromRupees(String(fields.get("budget")))
    const guests = Number(fields.get("guests"))
    const minimum = Number(fields.get("minimum"))
    const venue = String(fields.get("venue")).trim()
    const notes = String(fields.get("notes")).trim()
    if (budget === null) return setError("Enter a positive budget in rupees with up to two decimal places.")
    if (!selected.length) return setError("Choose at least one wedding function.")
    if (!Number.isInteger(minimum) || !Number.isInteger(guests) || minimum < 1 || minimum > guests)
      return setError("Minimum guest count must be between one and your preferred guest count.")
    if (!venue) return setError("Enter a venue preference.")
    const payload: SubmissionInput = {
      budget_paise: budget,
      functions: weddingFunctions.filter(item => selected.includes(item)),
      required_functions: weddingFunctions.filter(item => required.includes(item)),
      minimum_guest_count: minimum,
      guest_count: guests,
      venue_preference: venue,
      flexibility_notes: notes || null,
    }
    const body = JSON.stringify(payload)
    if (pending.current?.body !== body) pending.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    try {
      await api<Submission>(token, `/negotiations/${negotiation.id}/submission`, {
        method: "PUT", body, headers: { "Idempotency-Key": pending.current.key },
      })
      setNotice("Your submission was saved.")
      await onSaved()
    } catch (error) {
      setError(message(error))
      if (error instanceof ApiError && error.status === 409) await onRefresh()
    } finally {
      setBusy(false)
    }
  }

  return <form onSubmit={submit} className="card submission-form">
    <div className="form-heading">
      <h2>Your submission</h2>
      <p className="muted">{draft && !saved ? "Review or edit your previous answers before submitting again." : "Set the limits your side can work with."}</p>
    </div>
    <section className="form-section">
      <h3><IndianRupee aria-hidden="true" /> Budget</h3>
      <p className="muted">Enter your family’s maximum across all functions. Shared costs are split equally, within each family’s limit.</p>
      <label>Maximum contribution (₹)
        <Input name="budget" inputMode="decimal" required aria-describedby="contribution-scope" defaultValue={startingValues ? rupees(startingValues.budget_paise) : ""} />
      </label>
      <p className="caption" id="contribution-scope">Your family’s total limit across all selected functions.</p>
    </section>
    <fieldset className="form-section">
      <legend><CalendarDays aria-hidden="true" /> Functions</legend>
      <p className="muted">Choose the functions you want and mark any that must be included.</p>
      <div className="function-list">
        {weddingFunctions.map(item => <div className="function-row" key={item}>
          <label className="check"><input type="checkbox" checked={selected.includes(item)}
            onChange={event => choose(item, event.target.checked)} /> {titles[item]}</label>
          <label className="check required-check"><input type="checkbox" checked={required.includes(item)}
            aria-label={`${titles[item]} is required`} disabled={!selected.includes(item)}
            onChange={event => setRequired(current => event.target.checked
              ? [...current, item] : current.filter(value => value !== item))} /> Required</label>
        </div>)}
      </div>
    </fieldset>
    <section className="form-section">
      <h3><UsersRound aria-hidden="true" /> Guest count</h3>
      <div className="fields">
        <label>Maximum guests<Input name="guests" type="number" min="1" max="2147483647" step="1" required defaultValue={startingValues?.guest_count} /></label>
        <label>Minimum count<Input name="minimum" type="number" min="1" max="2147483647" step="1" required defaultValue={startingValues?.minimum_guest_count} /></label>
      </div>
    </section>
    <section className="form-section">
      <h3><MapPin aria-hidden="true" /> Venue</h3>
      <label>Venue preference in {negotiation.city}
        <Input name="venue" required maxLength={250} defaultValue={startingValues?.venue_preference} placeholder="For example, an indoor banquet hall" />
      </label>
      <p className="caption">Your preference is shared after both families submit. The cost check uses venues with published prices on file.</p>
      <label>Flexibility notes <span className="muted">(optional)</span>
        <textarea className="control" name="notes" rows={3} maxLength={2000} defaultValue={startingValues?.flexibility_notes ?? ""} />
      </label>
    </section>
    <div className="form-actions">
      <ErrorMessage error={error} />
      {notice && <p role="status" className="notice"><Check size={16} aria-hidden="true" /> {notice}</p>}
      <Button type="submit" disabled={busy}>{busy ? "Saving…" : saved ? "Save changes" : "Save submission"}</Button>
      <p className="muted"><LockKeyhole size={15} aria-hidden="true" /> Your answers are private until both families submit. Access is limited to the two linked accounts. Deleting this negotiation removes access for both. This planning aid does not create a binding agreement.</p>
    </div>
  </form>
}

export function SubmissionSummary({ submission, ownSide, name }: { submission: Submission; ownSide: boolean; name: string }) {
  return <article className="card family-card" data-side={submission.side}>
    <header className="family-card-heading">
      <WeddingAvatar portrait={familyPortrait[submission.side]} size={64} />
      <div>
        <h3>{name}</h3>
        <p className="caption">{ownSide ? "Your family" : "Other family"}</p>
      </div>
    </header>
    <dl className="summary-list">
      <div><dt><IndianRupee size={16} aria-hidden="true" /> Maximum contribution</dt><dd>{rupees(submission.budget_paise, true)}</dd></div>
      <div><dt><UsersRound size={16} aria-hidden="true" /> Guest range</dt><dd>{submission.minimum_guest_count.toLocaleString("en-IN")} to {submission.guest_count.toLocaleString("en-IN")}</dd></div>
      <div><dt><CalendarDays size={16} aria-hidden="true" /> Functions</dt><dd><ul className="family-functions">{submission.functions.map(item =>
        <li key={item}>{titles[item]}{submission.required_functions.includes(item) && <small>Required</small>}</li>)}</ul></dd></div>
      <div><dt><MapPin size={16} aria-hidden="true" /> Venue preference</dt><dd>{submission.venue_preference}</dd></div>
      {submission.flexibility_notes && <div><dt>Flexibility notes</dt><dd>{submission.flexibility_notes}</dd></div>}
    </dl>
  </article>
}
