import { useState } from "react"
import { MapPin, SlidersHorizontal } from "lucide-react"
import { participantName, rupees, type Negotiation, type SubmissionInput } from "./api"
import { Button } from "./ui"
import type { Proposal } from "./wedding-negotiation"

// Match the reference venues and seated ranges used by backend/vendor_pricing.py.
const cities: Record<string, { venue: string; min: number; max: number; tip: string }> = {
  mumbai: { venue: "Panjiwadi", min: 1, max: 450, tip: "Compare the full-day hall rate with separate bookings. Ask about parking and time between functions." },
  kolhapur: { venue: "Supreme Shubharambh Lawns & Banquet Hall", min: 160, max: 400, tip: "Check the minimum booking size and whether indoor backup for the lawn costs extra." },
  bengaluru: { venue: "Celebration Park", min: 1, max: 300, tip: "Ask for a fresh rental quote and allow travel time between the ceremony and reception." },
}
function localVenue(city: string) {
  const key = city.trim().toLowerCase()
  return Object.hasOwn(cities, key) ? cities[key] : key === "bangalore" ? cities.bengaluru : undefined
}
export function CityGuide({ city, guests }: { city: string; guests: number }) {
  const item = localVenue(city)
  if (!city.trim()) return null
  return <details className="city-guide">
    <summary><MapPin size={16} /> Planning in {city}</summary>
    {item ? <>
      <p><strong>{item.venue}</strong> · {item.min === 1 ? "Up to " : item.min + "–"}{item.max} seated</p>
      {guests > 0 && <p>{guests > item.max ? "Your list exceeds this reference by " + (guests - item.max) + " seats." :
        guests < item.min ? "Your list is below this reference range. Check minimum billing." : "Your list fits this reference range."}</p>}
      <p>{item.tip}</p>
      <small>Planning reference only. Confirm capacity, prices and availability directly.</small>
    </> : <p>No verified local reference here yet. Ask for a written hall quote, minimum meal count and travel costs for each function.</p>}
  </details>
}

const money = (amount: bigint) => rupees(amount < 0n ? -amount : amount, true)
function CompareVenues({ terms, count, guests }: {
  terms: SubmissionInput[]; count: number; guests: number
}) {
  const options = terms.flatMap(t => {
    const q = t.wedding_preferences
    if (!q || q.venue_per_event_paise == null) return []
    const hall = BigInt(q.venue_per_event_paise) * BigInt(count)
    return [{ city: q.city, venue: t.venue_preference, hall, meal: q.catering_per_guest_paise, travel: q.transport_paise }]
  })
  if (options.length !== 2) return null
  const includeMeals = options.every(o => o.meal != null)
  const includeTravel = options.every(o => o.travel != null)
  const costs = options.map(o => o.hall + (includeMeals ? BigInt(o.meal!) * BigInt(guests * count) : 0n) + (includeTravel ? BigInt(o.travel!) : 0n))
  const diff = costs[0]-costs[1]
  return <details className="city-guide">
    <summary>Compare the two venue quotes</summary>
    <p>Family rates for {count} functions · hall rental{includeMeals && " + meals"}{includeTravel && " + transport"}. Excludes taxes and other costs.</p>
    {options.map((o,i) => <p key={i}>{o.venue}, {o.city} · <strong>{money(costs[i])}</strong></p>)}
    {diff === 0n ? <p>The quoted costs match.</p> :
      <p>{options[diff < 0n ? 0 : 1].venue} saves {money(diff)}. {includeTravel ? "Check what’s included in each quote." : "Check whether extra travel and accommodation would offset the saving."}</p>}
  </details>
}

export function PlanTools({ plan, negotiation, terms, onDraft }: {
  plan: Proposal; negotiation: Negotiation; terms: SubmissionInput[]; onDraft?: (count: number) => void
}) {
  const [guests, setGuests] = useState(plan.guests)
  const [mealDiscount, setMealDiscount] = useState(0)
  const { dulha, dulhan } = plan.assessments
  const meal = plan.costs.find(c => c.category === "catering")
  const tax = plan.costs.find(c => c.category === "tax")
  if (!meal?.unit_paise || !tax) return null
  const venue = localVenue(plan.city)
  const known = venue?.venue.toLowerCase() === plan.venue.toLowerCase() ? venue : undefined
  const min = Math.max(dulha.guest_minimum, dulhan.guest_minimum, known?.min ?? 1)
  const max = Math.min(dulha.guest_maximum, dulhan.guest_maximum, known?.max ?? 100000)
  const budget = BigInt(dulha.cap_paise) + BigInt(dulhan.cap_paise)
  const original = BigInt(plan.total_paise)
  const fixed = original - BigInt(meal.amount_paise) - BigInt(tax.amount_paise)
  const mealRate = BigInt(meal.unit_paise) * BigInt(100 - mealDiscount) / 100n
  const perGuest = (mealRate || 1n) * BigInt(plan.functions.length)
  function price(n: number) {
    const sub = fixed + BigInt(n) * perGuest
    return sub + (tax!.provenance === "entered" ? BigInt(tax!.amount_paise) : (sub * 18n + 99n) / 100n)
  }
  const total = price(guests)
  const share = total * BigInt(dulha.cap_paise) / budget
  const subtotalLimit = tax.provenance === "entered" ? budget - BigInt(tax.amount_paise) : budget * 100n / 118n
  const affordable = Math.min(max, Number((subtotalLimit - fixed) / perGuest))
  const compromise = price(plan.guests) > budget ? affordable : Math.max(min, Math.min(max, plan.guests - Math.ceil(plan.guests * .1)))
  const fits = min <= max && guests >= min && guests <= max
  const minimum = Math.min(plan.guests, min, Math.max(1, Math.floor(plan.guests * .6)))
  const maximum = Math.min(100000, Math.max(plan.guests, max, Math.ceil(plan.guests * 1.25)))
  return <details className="round-costs simulator">
    <summary><SlidersHorizontal size={16} /> What if we change the guest list?</summary>
    <div className="tool-panel stack">
      <div className="sim-head"><label htmlFor="try-guests">Guests · {guests.toLocaleString("en-IN")}</label>
        <button type="button" onClick={() => { setGuests(plan.guests); setMealDiscount(0) }}>Reset</button></div>
      <input id="try-guests" type="range" min={minimum} max={maximum} value={guests} onChange={e => setGuests(Number(e.target.value))} />
      <label>Try a lower meal quote
        <select className="control" value={mealDiscount} onChange={e => setMealDiscount(Number(e.target.value))}>
          {[0,5,10,15,20].map(cut => <option key={cut} value={cut}>
            {cut === 0 ? "Current rate" : cut + "% less"} · {money(BigInt(meal.unit_paise!) * BigInt(100-cut) / 100n || 1n)} per meal
          </option>)}
        </select>
      </label>
      <div className="sim-total" aria-live="polite">
        <strong>{money(total)}</strong>
        <span>{total === original ? "Current estimate" : money(total-original) + (total < original ? " saved" : " extra")}</span>
        <span>{money(budget-total)} {total > budget ? "over budget" : "left in budget"}</span>
      </div>
      <div className="sim-shares">{(["dulha","dulhan"] as const).map(side => <div key={side}>
        <span>{participantName(negotiation, side)}</span><strong>{money(side === "dulha" ? share : total-share)}</strong>
      </div>)}</div>
      <p className="caption">Each guest adds {money(perGuest)} in meals across {plan.functions.length} functions. {tax.provenance === "entered" ? "Entered tax stays fixed." : "Includes an 18% tax reserve."} Other costs stay fixed.</p>
      <div className="compromise">
        {min > max ? <p>There’s no shared guest range. Review the minimums and venue capacity before retrying.</p> :
          affordable < min ? <p>Even at {min} guests, you need to save {money(price(min)-budget)}. Compare venue quotes or trim décor before retrying.</p> :
          compromise === plan.guests ? <p>This guest count already fits the shared limits. You can add up to {affordable - plan.guests} guests within this estimate.</p> :
          <><p>Try {compromise} guests. {price(compromise) < original ? "Save " + money(original-price(compromise) ) : "Stay within budget"} while meeting both guest ranges.</p>
            <Button type="button" variant="outline" onClick={() => setGuests(compromise)}>Try {compromise} guests</Button></>}
      </div>
      {!fits && <p className="caption">Outside the shared guest or seating limits.</p>}
      <CompareVenues terms={terms} count={plan.functions.length} guests={guests} />
      <CityGuide city={plan.city} guests={guests} />
      {mealDiscount > 0 && <p className="caption">This price is hypothetical. Get a quote before entering a new meal rate in your terms.</p>}
      {mealDiscount === 0 && onDraft && guests !== plan.guests && fits && total <= budget &&
        <Button type="button" onClick={() => onDraft(guests)}>Review {guests} as my maximum</Button>}
      <p className="caption">Private preview. Only sending revised terms changes your next round.</p>
    </div>
  </details>
}
