import { createClient } from "@supabase/supabase-js"

const { VITE_SUPABASE_URL, VITE_SUPABASE_PUBLISHABLE_KEY, VITE_API_ORIGIN } = import.meta.env
const apiOrigin = VITE_API_ORIGIN?.replace(/\/$/, "") ?? ""

export function apiUrl(path: string) {
  return `${apiOrigin}/api/v1${path}`
}

export const authClient = VITE_SUPABASE_URL && VITE_SUPABASE_PUBLISHABLE_KEY
  ? createClient(VITE_SUPABASE_URL, VITE_SUPABASE_PUBLISHABLE_KEY, {
      auth: { flowType: "pkce", detectSessionInUrl: true },
    })
  : null

export type Side = "dulhan" | "dulha"
export type State = "CREATED" | "BOTH_SIDES_SUBMITTED" | "VENDOR_GROUNDING" | "NEGOTIATING" | "ACCEPTED" | "FLAGGED_GAP"
export const weddingFunctions = ["engagement", "sangeet", "wedding", "reception"] as const
export type WeddingFunction = typeof weddingFunctions[number]
export type WeddingPreferences = {
  city: string
  venue_per_event_paise?: number | null
  tax_paise?: number | null
  catering_per_guest_paise?: number | null
  decor_paise?: number | null
  photography_paise?: number | null
  transport_paise?: number | null
}
export type SubmissionInput = {
  budget_paise: number
  functions: WeddingFunction[]
  required_functions: WeddingFunction[]
  guest_count: number
  minimum_guest_count: number
  venue_preference: string
  flexibility_notes: string | null
  wedding_preferences?: WeddingPreferences | null
}
export type Submission = SubmissionInput & { side: Side; submitted_at: string }
export type Execution = { status: "waiting" | "queued" | "running" | "stuck" | "done"; can_resume: boolean; retry_at?: string | null }
export const executionName = { waiting: "Waiting for submissions", queued: "Queued", running: "In progress", stuck: "Needs attention", done: "Complete" }
export type ResultKind = "fit" | "conflict" | "unpriced"
export const resultName = { fit: "Saved cost estimate", conflict: "Some limits don’t fit", unpriced: "Venue pricing incomplete" }
export type Summary = { submitted?: boolean; responded?: boolean; round_number?: number | null; id: string; city: string; state: State; side: Side; host_name?: string | null; member_names?: Partial<Record<Side, string>>; execution?: Execution; result_kind?: ResultKind | null; created_at?: string | null; decision_version?: 1 | 2 | 3 }
export type InvitePreview = { host_name: string | null; side: Side }
export type VenueReference = { name: string; source: string; vegetarian_paise: number; non_vegetarian_paise: number }
export type Negotiation = Summary & {
  created_by?: string
  previous_attempt_id: string | null
  submissions: Submission[]
  run_retryable: boolean
  run_budget_exhausted: boolean
  venue_reference?: VenueReference | null
  other_submitted?: boolean
}
export type Plan = {
  allocations_paise: Partial<Record<WeddingFunction, number>>
  dulha_contribution_paise: number
  dulhan_contribution_paise: number
  total_paise: number
  guest_count: number
  venue_type: string
  cost_basis: "venue_rental" | "function_estimate"
}
export type Round = {
  round_number: number
  proposal: Plan
  side_reactions: Record<Side, { accepted: boolean; reason: string }>
  mediator_note: string
}
export type Outcome =
  | { state: "ACCEPTED"; outcome: Plan; result_facts?: ResultFacts }
  | { state: "FLAGGED_GAP"; outcome: { conflicting_constraints: ("budget" | "functions" | "guest_count" | "venue")[]; explanation: string }; result_facts?: ResultFacts }
export type ResultFacts = {
  kind: ResultKind
  minimum_guests: number
  maximum_guests: number
  required_functions: WeddingFunction[]
  pricing: "verified" | "incomplete" | "not_checked"
  quotes: { function: WeddingFunction; source: string | null; source_updated_at: string }[]
}
export type LiveState = Pick<Negotiation, "state" | "run_retryable" | "run_budget_exhausted" | "execution"> & { round_number: number | null }
export type Invite = {
  status: "active" | "redeemed" | "revoked" | "expired" | "unavailable"
  expires_at: string | null
  token: string | null
}

export const sideName = { dulhan: "Dulhan’s side", dulha: "Dulha’s side" }
export const otherSide = { dulha: "dulhan", dulhan: "dulha" } as const
export function participantName(plan: Summary, side: Side) {
  return plan.member_names?.[side] ?? sideName[side]
}
export const stateName: Record<State, string> = {
  CREATED: "Collecting submissions",
  BOTH_SIDES_SUBMITTED: "Submissions received",
  VENDOR_GROUNDING: "Checking prices",
  NEGOTIATING: "Negotiation in progress",
  ACCEPTED: "Completed",
  FLAGGED_GAP: "Needs review",
}

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message)
  }
}

export async function apiResponse(token: string, path: string, options: RequestInit = {}): Promise<Response> {
  const headers = new Headers(options.headers)
  headers.set("Authorization", `Bearer ${token}`)
  if (options.body) headers.set("Content-Type", "application/json")
  const response = await fetch(apiUrl(path), { ...options, headers, cache: "no-store" })
  if (!response.ok) {
    const messages: Record<number, string> = {
      401: "Sign in again to continue.",
      403: "This account can’t complete that action.",
      404: "Negotiation unavailable.",
      409: "This plan has changed. Refresh the page and try again.",
      422: "Check the form and try again.",
      429: "You’ve reached the request limit. Try again later.",
    }
    throw new ApiError(response.status, messages[response.status] ?? "We couldn’t complete that request. Try again shortly.")
  }
  return response
}

export async function api<T>(token: string, path: string, options: RequestInit = {}): Promise<T> {
  const response = await apiResponse(token, path, options)
  return response.status === 204 ? undefined as T : await response.json() as T
}

export function message(error: unknown) {
  return error instanceof ApiError ? error.message : "We couldn’t connect. Try again."
}

export function paiseFromRupees(text: string) {
  const normalized = text.trim()
  if (!/^\d{1,14}(\.\d{1,2})?$/.test(normalized)) return null
  const [whole, fraction = ""] = normalized.split(".")
  const paise = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0"))
  return paise > 0n && paise <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(paise) : null
}

export function rupees(paise: number | bigint, display = false) {
  const value = BigInt(paise)
  const whole = value / 100n
  const fraction = value % 100n
  const amount = display ? `₹${whole.toLocaleString("en-IN")}` : String(whole)
  return fraction ? `${amount}.${String(fraction).padStart(2, "0")}` : amount
}

export function pdfFilename(response: Response) {
  const header = response.headers.get("Content-Disposition") ?? ""
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)
  return encoded ? decodeURIComponent(encoded[1]) : /filename="([^"]+)"/i.exec(header)?.[1] ?? "samjhauta.pdf"
}
