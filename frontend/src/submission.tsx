import { CityGuide } from "./plan-tools"
import { notifySaved } from "./save-notice"
import { LoadingLogo, familyPortrait, WeddingAvatar } from "./wedding-art"
import { CalendarDays, IndianRupee, LockKeyhole, MapPin, UsersRound } from "lucide-react"
import { useRef, useState, type FormEvent } from "react"
import { ApiError, api, message, paiseFromRupees, rupees, weddingFunctions, type Negotiation, type Submission, type SubmissionInput, type WeddingFunction, type WeddingPreferences } from "./api"
import { Button, ErrorMessage, Input } from "./ui"

const titles: Record<WeddingFunction, string> = {
  engagement: "Engagement", sangeet: "Sangeet", wedding: "Wedding", reception: "Reception",
}
const costFields = [
  ["venue_per_event_paise", "Venue rental per function"],
  ["tax_paise", "Taxes for the full plan"],
  ["catering_per_guest_paise", "Catering per guest per meal"],
  ["decor_paise", "Décor for the full plan"],
  ["photography_paise", "Photography for the full plan"],
  ["transport_paise", "Transport for the full plan"],
] as const

export function SubmissionForm({ negotiation, token, onSaved, onRefresh, draft, revision, onRevision }: {
  negotiation: Negotiation
  token: string
  onSaved?: () => Promise<void>
  onRefresh?: () => Promise<void>
  draft?: Submission
  revision?: Submission
  onRevision?: (input: SubmissionInput) => Promise<void>
}) {
  const saved = negotiation.submissions.find(item => item.side === negotiation.side)
  const startingValues = revision ?? saved ?? draft
  const collaborative = negotiation.decision_version === 3
  const [cityGuide, setCityGuide] = useState(startingValues?.wedding_preferences?.city ?? negotiation.city)
  const [guestGuide, setGuestGuide] = useState(startingValues?.guest_count ?? 0)
  const [selected, setSelected] = useState<WeddingFunction[]>(startingValues?.functions ?? [])
  const [required, setRequired] = useState<WeddingFunction[]>(startingValues?.required_functions ?? [])
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState("")
  const pending = useRef<{ body: string; key: string } | null>(null)

  function choose(value: WeddingFunction, checked: boolean) {
    setSelected(current => checked ? [...current, value] : current.filter(item => item !== value))
    if (!checked) setRequired(current => current.filter(item => item !== value))
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setError("")
    const fields = new FormData(event.currentTarget)
    const budget = paiseFromRupees(String(fields.get("budget")))
    const guests = Number(fields.get("guests"))
    const minimum = Number(fields.get("minimum"))
    const venue = String(fields.get("venue")).trim()
    const notes = String(fields.get("notes")).trim()
    if (budget === null) return setError("Enter a positive budget in rupees with up to two decimal places.")
    if (!selected.length) return setError("Choose at least one wedding function.")
    if (!Number.isInteger(minimum) || !Number.isInteger(guests) || minimum < 1 || minimum > guests)
      return setError("Minimum guests must be at least one and no higher than maximum guests.")
    if (!venue) return setError("Enter a venue preference.")
    let wedding_preferences: WeddingPreferences | undefined
    if (collaborative) {
      const city = String(fields.get("city")).trim()
      if (!city) return setError("Enter your preferred city.")
      wedding_preferences = { city }
      for (const [field, label] of costFields) {
        const value = String(fields.get(field) ?? "").trim()
        if (!value) continue
        const price = /^0(?:\.00?)?$/.test(value) ? 0 : paiseFromRupees(value)
        const maximum = field === "catering_per_guest_paise" ? 100_000_000 : 1_000_000_000_000
        if (price === null || price > maximum || (field === "catering_per_guest_paise" && price === 0))
          return setError(`Enter a valid rupee amount for ${label.toLowerCase()} or leave it blank.`)
        wedding_preferences[field] = price
      }
    }
    const payload: SubmissionInput = {
      budget_paise: budget,
      functions: weddingFunctions.filter(item => selected.includes(item)),
      required_functions: weddingFunctions.filter(item => required.includes(item)),
      minimum_guest_count: minimum,
      guest_count: guests,
      venue_preference: venue,
      flexibility_notes: notes || null,
      ...(wedding_preferences ? { wedding_preferences } : {}),
    }
    const body = JSON.stringify(payload)
    if (pending.current?.body !== body) pending.current = { body, key: crypto.randomUUID() }
    setBusy(true)
    try {
      if (onRevision) {
        await onRevision(payload)
        return
      }
      await api<Submission>(token, `/negotiations/${negotiation.id}/submission`, {
        method: "PUT", body, headers: { "Idempotency-Key": pending.current.key },
      })
      notifySaved("Your submission was saved.")
      await onSaved?.()
    } catch (error) {
      setError(message(error))
      if (error instanceof ApiError && error.status === 409) await onRefresh?.()
    } finally {
      setBusy(false)
    }
  }

  return <form onSubmit={submit} className="card submission-form">
    <div className="form-heading">
      <h2>{onRevision ? "Revise your family’s terms" : "Your family’s preferences"}</h2>
      <p className="muted">{onRevision ? "Your updated terms will be shared and used in the next proposal." : draft && !saved ? "Review or edit your previous answers before submitting again." : "Budget, celebrations, guests and venue. Both families will review a proposal after you both save."}</p>
    </div>
    <section className="form-section">
      <h3><IndianRupee aria-hidden="true" /> Budget</h3>
      <p className="muted">{collaborative ? "We’ll propose each family’s share in proportion to what they can contribute. Both families review the split." : "Enter your family’s maximum across all functions. Shared costs are split equally, within each family’s limit."}</p>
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
        <label>Maximum guests<Input name="guests" onInput={e => setGuestGuide(Number(e.currentTarget.value))} type="number" min="1" max={collaborative ? 100000 : 2147483647} step="1" required defaultValue={startingValues?.guest_count} /></label>
        <label>Minimum count<Input name="minimum" type="number" min="1" max={collaborative ? 100000 : 2147483647} step="1" required defaultValue={startingValues?.minimum_guest_count} /></label>
      </div>
    </section>
    <section className="form-section">
      <h3><MapPin aria-hidden="true" /> Venue</h3>
      {collaborative && <label>Preferred city<Input name="city" onChange={e => setCityGuide(e.target.value)} maxLength={120} required defaultValue={startingValues?.wedding_preferences?.city ?? negotiation.city} /></label>}
      <label>{collaborative ? "Venue preference" : `Venue preference in ${negotiation.city}`}
        <Input name="venue" required maxLength={250} defaultValue={startingValues?.venue_preference} placeholder="For example, an indoor banquet hall" />
      </label>
      {collaborative && <CityGuide city={cityGuide} guests={guestGuide} />}
      <label>Flexibility notes <span className="muted">(optional)</span>
        <textarea className="control" name="notes" rows={3} maxLength={2000} defaultValue={startingValues?.flexibility_notes ?? ""} />
      </label>
    </section>
    {collaborative && <details className="form-section">
      <summary>Enter your own quotes or costs (optional)</summary>
      <div className="stack">
        <p className="caption">Enter amounts for your preferred city. Enter the venue rate for your named venue. Blank fields use published prices where available or planning estimates.</p>
        <div className="fields">
          {costFields.map(([field, label]) => <label key={field}>{label} (₹)
            <Input name={field} inputMode="decimal" defaultValue={startingValues?.wedding_preferences?.[field] == null ? "" : rupees(startingValues.wedding_preferences[field]!)} />
          </label>)}
        </div>
      </div>
    </details>}
    <div className="form-actions">
      <ErrorMessage error={error} />
      {!onRevision && negotiation.other_submitted && <p className="notice">The other family has submitted. Saving now shares both sets of answers and starts the comparison.</p>}
      <Button type="submit" disabled={busy}>{busy && <LoadingLogo />}{busy ? "Saving…" : onRevision ? "Send revised terms" : saved ? "Save changes" : "Save submission"}</Button>
      {!onRevision && <p className="muted"><LockKeyhole size={15} aria-hidden="true" /> Your answers are private until both families submit. Only the two linked accounts can access the plan. This planning aid does not create a binding agreement.</p>}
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
      {submission.wedding_preferences && <div><dt>Preferred city</dt><dd>{submission.wedding_preferences.city}</dd></div>}
      {submission.flexibility_notes && <div><dt>Flexibility notes</dt><dd>{submission.flexibility_notes}</dd></div>}
    </dl>
  </article>
}
