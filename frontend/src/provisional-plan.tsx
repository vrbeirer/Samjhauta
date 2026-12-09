import { rupees, participantName, weddingFunctions, type Negotiation } from "./api"

function names(values: readonly string[]) {
  return values.map(value => value.charAt(0).toUpperCase() + value.slice(1)).join(", ")
}

const guestNumber = new Intl.NumberFormat("en-IN")

export function ProvisionalPlan({ negotiation }: { negotiation: Negotiation }) {
  const dulhan = negotiation.submissions.find(item => item.side === "dulhan")
  const dulha = negotiation.submissions.find(item => item.side === "dulha")
  if (!dulhan || !dulha) return null

  const minimum = Math.max(dulha.minimum_guest_count, dulhan.minimum_guest_count)
  const maximum = Math.min(dulha.guest_count, dulhan.guest_count)
  const guestOverlap = minimum <= maximum
  const guestRange = (low: number, high: number) => low === high ? guestNumber.format(low)
    : `${guestNumber.format(low)}–${guestNumber.format(high)}`
  const shared = weddingFunctions.filter(item => dulha.functions.includes(item) && dulhan.functions.includes(item))
  const requiredByOne = weddingFunctions.filter(item => !shared.includes(item) &&
    (dulha.required_functions.includes(item) || dulhan.required_functions.includes(item)))
  const optionalByOne = weddingFunctions.filter(item => !shared.includes(item) && !requiredByOne.includes(item) &&
    (dulha.functions.includes(item) || dulhan.functions.includes(item)))
  const combined = BigInt(dulha.budget_paise) + BigInt(dulhan.budget_paise)
  const reference = negotiation.venue_reference
  const lowestRate = reference ? BigInt(Math.min(reference.vegetarian_paise, reference.non_vegetarian_paise)) : null
  const cateringMinimum = guestOverlap && lowestRate !== null ? lowestRate * BigInt(minimum) : null
  const venueMatches = dulha.venue_preference.trim().toLowerCase() === dulhan.venue_preference.trim().toLowerCase()

  return <>
    <dl className="plan-facts">
      <div><dt>Shared guest range</dt><dd>{guestOverlap ? guestRange(minimum, maximum) : "No overlap"}</dd></div>
      <div><dt>Combined budget ceiling</dt><dd>{rupees(combined, true)}</dd></div>
      <div><dt>Functions both families selected</dt><dd>{shared.length ? names(shared) : "None yet"}</dd></div>
    </dl>
    <div className="plan-allocation">
      <section className="stack">
        <h3>Guest count</h3>
        {guestOverlap ? <p>Use {guestNumber.format(minimum)} guests as the starting count for a quote. It’s within both families’ limits.</p>
          : <p>{participantName(negotiation, "dulhan")} allows {guestRange(dulhan.minimum_guest_count, dulhan.guest_count)} and {participantName(negotiation, "dulha")} allows {guestRange(dulha.minimum_guest_count, dulha.guest_count)}. One family would need to adjust its range by at least {guestNumber.format(minimum - maximum)} to find a shared count.</p>}
      </section>
      <section className="stack">
        <h3>Functions</h3>
        <p>{shared.length ? `Start with ${names(shared)}.` : "Choose a function both families can include."}
          {requiredByOne.length > 0 && <> Ask the other family to confirm {names(requiredByOne)}, which one side marked as required.</>}
          {optionalByOne.length > 0 && <> Price {names(optionalByOne)} separately as optional items.</>}
        </p>
      </section>
      <section className="stack">
        <h3>Venue and budget</h3>
        <p>{venueMatches ? <>Both families requested <strong>{dulha.venue_preference}</strong>.</>
          : <>Compare the two venue preferences: <strong>{dulhan.venue_preference}</strong> and <strong>{dulha.venue_preference}</strong>.</>}
          {cateringMinimum !== null && <> At the lowest listed plate rate, one meal for {guestNumber.format(minimum)} guests starts at <strong>{rupees(cateringMinimum, true)}</strong> before taxes.
            {cateringMinimum > combined && <> That alone exceeds the combined budget by {rupees(cateringMinimum - combined, true)}.</>}</>}
        </p>
      </section>
    </div>
    {reference && <div className="notice stack">
      <h3>{reference.name} catering reference</h3>
      <p>From {rupees(reference.vegetarian_paise, true)} per vegetarian plate and {rupees(reference.non_vegetarian_paise, true)} per non-vegetarian plate, before taxes.</p>
      <a className="transcript-jump" href={reference.source} target="_blank" rel="noreferrer">View published rates</a>
    </div>}
  </>
}
