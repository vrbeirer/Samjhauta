import { execFile } from "node:child_process"
import { existsSync } from "node:fs"
import { readFile } from "node:fs/promises"
import { fileURLToPath } from "node:url"
import { promisify } from "node:util"
import { expect, test, type Page } from "@playwright/test"

const supabase = `http://127.0.0.1:${Number(process.env.SAMJHAUTA_TEST_API_PORT || 54321)}`
const mailpit = `http://127.0.0.1:${Number(process.env.SAMJHAUTA_TEST_MAIL_PORT || 54324)}`
const password = "FixturePassword628!"
const replacement = "UpdatedFixturePassword829!"
const secret = process.env.SUPABASE_SERVICE_ROLE_KEY

async function emailCode(email: string, subject: string) {
  let code = ""
  await expect.poll(async () => {
    const response = await fetch(`${mailpit}/api/v1/messages`)
    if (!response.ok) return ""
    const { messages } = await response.json()
    const match = messages.find((item: { Subject: string; To: { Address: string }[] }) =>
      item.Subject === subject && item.To.some(to => to.Address === email),
    )
    if (!match) return ""
    const mail = await fetch(`${mailpit}/api/v1/message/${match.ID}`).then(response => response.json())
    code = /\b[0-9]{6,10}\b/.exec(`${mail.Text ?? ""} ${mail.HTML ?? ""}`)?.[0] ?? ""
    return code
  }, { timeout: 15000, intervals: [250, 500, 1000] }).not.toBe("")
  return code
}

async function signUp(page: Page, email: string) {
  await page.getByRole("button", { name: "Create an account" }).click()
  await page.getByLabel("Email address").fill(email)
  await page.getByLabel("Password", { exact: true }).fill(password)
  await page.getByRole("button", { name: "Create account", exact: true }).click()
  await expect(page.getByRole("heading", { name: "Verify your email" })).toBeVisible()
  await page.getByLabel("Verification code").fill(await emailCode(email, "Verify your Samjhauta email address"))
  await page.getByRole("button", { name: "Verify email" }).click()
}

async function submitSide(page: Page, budget: string, venue: string, guests = "100", minimum = "75") {
  await page.getByLabel("Maximum contribution (₹)").fill(budget)
  await page.getByRole("checkbox", { name: "Wedding", exact: true }).check()
  await page.getByRole("checkbox", { name: "Wedding is required" }).check()
  await page.getByLabel("Maximum guests").fill(guests)
  await page.getByLabel("Minimum count").fill(minimum)
  await page.getByLabel(/Venue preference in/).fill(venue)
  await page.getByRole("button", { name: "Save submission", exact: true }).click()
}

async function checkWidths(page: Page) {
  const original = page.viewportSize()!
  for (const [width, height] of [[320, 640], [360, 800], [844, 390], [768, 1024], [1024, 768], [1440, 900], [1920, 1080]]) {
    await page.setViewportSize({ width, height })
    expect(await page.evaluate(() => document.documentElement.scrollWidth), new URL(page.url()).pathname + " at " + width).toBeLessThanOrEqual(width)
  }
  await page.setViewportSize(original)
}

test("the public homepage works at mobile width with reduced motion", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: "reduce" })
  await page.goto("/")
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/Two families\.\s*One wedding\./)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  const tour = page.locator("video")
  await expect(tour).toHaveAttribute("controls", "")
  await expect(page.getByText("designed and developed by pranav © 2027")).toBeVisible()
  await tour.evaluate((video: HTMLVideoElement) => { video.preload = "metadata"; video.load() })
  await expect.poll(() => tour.evaluate((video: HTMLVideoElement) => video.duration)).toBeCloseTo(30, 1)
  const couple = page.getByRole("img", { name: /couple holding hands/ })
  await expect(couple).toHaveAttribute("src", "/wedding-table.webp")
  await expect.poll(() => couple.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(600)
  await expect(page.locator(".hero-copy h1 span").first()).toHaveCSS("animation-name", "none")
  await expect(page.getByRole("link", { name: "Start a wedding plan" }).first()).toBeInViewport()
  await page.screenshot({ path: testInfo.outputPath("home-mobile.png") })
  const steps = page.getByRole("region", { name: "How it works" })
  await expect(steps.getByRole("listitem")).toHaveCount(3)
  await expect(steps.getByText(/Each family enters its maximum contribution/)).toBeVisible()
  await page.getByRole("button", { name: /See the revised plan/ }).click()
  await expect(page.getByText(/Both accepted/)).toBeVisible()
  await page.getByRole("button", { name: /Compare with round 1/ }).click()
  await expect(page.getByText("₹50,000 over budget")).toBeVisible()
  await page.getByRole("slider").press("Home")
  await expect(page.getByText("₹90,000 under budget")).toBeVisible()
  await page.getByText("Who can see our budget?", { exact: true }).click()
  await expect(page.getByText(/Before both submissions are saved, only your side/)).toBeVisible()
  await page.getByRole("link", { name: "Start a wedding plan" }).first().click()
  await expect(page).toHaveURL(/\/signup$/)
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible()
})

test("the desktop homepage loads the wedding photograph and keeps route assets separate", async ({ page, context }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const assets = new Set<string>()
  page.on("request", request => assets.add(new URL(request.url()).pathname))
  const homeAsset = /^\/(?:assets\/home-[^/]+\.(?:js|css)|src\/home\.(?:tsx|css)|(?:wedding|planning)-table\.webp)$/
  const appAsset = /^\/(?:assets\/(?:app|workspace)-[^/]+\.(?:js|css)|src\/(?:app|workspace)\.tsx)$/

  await page.goto("/")
  const tour = page.locator("video")
  await expect(tour).toHaveAttribute("controls", "")
  await expect(page.getByText("designed and developed by pranav © 2027")).toBeVisible()
  await tour.evaluate((video: HTMLVideoElement) => { video.preload = "metadata"; video.load() })
  await expect.poll(() => tour.evaluate((video: HTMLVideoElement) => video.duration)).toBeCloseTo(30, 1)
  const couple = page.getByRole("img", { name: /couple holding hands/ })
  await expect(couple).toHaveAttribute("src", "/wedding-table.webp")
  await expect.poll(() => couple.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(600)
  expect(assets.has("/wedding-table.webp")).toBe(true)
  expect([...assets].some(path => homeAsset.test(path))).toBe(true)
  expect([...assets].some(path => appAsset.test(path))).toBe(false)

  await expect(page.locator(".hero-actions")).toHaveCSS("opacity", "1")
  await page.screenshot({ path: testInfo.outputPath("home-desktop.png") })
  await page.getByRole("link", { name: "Try a sample" }).click()
  await expect(page.getByRole("slider")).toBeInViewport()
  await expect(page.locator(".estimate")).toHaveCSS("opacity", "1")
  await page.screenshot({ path: testInfo.outputPath("home-example.png") })
  const workspace = await context.newPage()
  const workspaceAssets = new Set<string>()
  workspace.on("request", request => workspaceAssets.add(new URL(request.url()).pathname))
  await workspace.goto("/app")
  await expect(workspace.getByRole("main")).toBeVisible()
  expect([...workspaceAssets].some(path => appAsset.test(path))).toBe(true)
  expect([...workspaceAssets].some(path => homeAsset.test(path))).toBe(false)
})

test("Google sign in starts Supabase PKCE and the callback offers email fallback", async ({ page }) => {
  await page.goto("/signin")
  const authorize = page.waitForRequest(request => request.url().startsWith(`${supabase}/auth/v1/authorize?`))
  await page.getByRole("button", { name: "Continue with Google" }).click()
  const query = new URL((await authorize).url()).searchParams
  expect(query.get("provider")).toBe("google")
  expect(query.get("redirect_to")).toBe("http://127.0.0.1:5173/auth/callback")
  expect(query.get("code_challenge_method")).toBe("s256")
  expect(query.get("code_challenge")).toBeTruthy()

  await page.goto("/auth/callback?error=access_denied")
  await expect(page.getByRole("alert")).toContainText("Google sign in could not be completed.")
  await expect(page.getByRole("button", { name: "Sign in", exact: true })).toBeVisible()
})

test("duplicate signup stays on sign-in, and a pasted reset code keeps all eight digits", async ({ page }) => {
  await page.route(`${supabase}/auth/v1/signup`, route => route.fulfill({ json: {
    id: "4aa52cbc-bc9e-4e4e-94a5-3281b680813a", email: "fixture@example.com", identities: [],
  } }))
  await page.route(`${supabase}/auth/v1/recover**`, route => route.fulfill({ json: {} }))
  await page.route(`${supabase}/auth/v1/verify`, route => route.fulfill({ status: 403, json: { error_code: "otp_expired" } }))

  await page.goto("/signup")
  await page.getByLabel("Email address").fill("fixture@example.com")
  await page.getByLabel("Password", { exact: true }).fill(password)
  await page.getByRole("button", { name: "Create account", exact: true }).click()
  await expect(page.getByRole("alert")).toContainText("already has an account")
  await expect(page.getByRole("heading", { name: "Welcome back" })).toBeVisible()

  await page.getByRole("button", { name: "Forgot password?" }).click()
  await page.getByRole("button", { name: "Send reset code" }).click()
  await expect(page.getByRole("status")).toContainText("a reset code is on its way")
  await page.getByLabel("Verification code").fill(" ０１２３ ４５６７ ")
  const request = page.waitForRequest(item => item.url() === `${supabase}/auth/v1/verify`)
  await page.getByRole("button", { name: "Verify reset code" }).click()
  expect((await request).postDataJSON()).toMatchObject({ token: "01234567", type: "recovery" })
  await expect(page.getByRole("alert")).toContainText("invalid or expired")
})

test("an invite shows its host and the assigned side before sign-in", async ({ page }) => {
  await page.route("**/api/v1/invites/preview", route => route.fulfill({ json: { host_name: "Asha Rao", side: "dulhan" } }))
  await page.goto(`/join#token=${"a".repeat(64)}`)
  await expect(page).toHaveURL(/\/join$/)
  await expect(page.getByText("Asha Rao invited you to Samjhauta.")).toBeVisible()
  await expect(page.getByText("Your role: Dulhan’s side")).toBeVisible()
})

test("missing venue prices show a finished result with a next step", async ({ page }) => {
  const id = "529a9d25-45de-4ef2-b5c3-d3c4e1cca5b8"
  const next = "7a054516-a444-4c3b-82b2-4e86b3d95f4b"
  const root = `**/api/v1/negotiations/${id}`
  await page.addInitScript(() => {
    localStorage.setItem("sb-127-auth-token", JSON.stringify({
      access_token: "fixture-token", refresh_token: "fixture-refresh", expires_at: Math.floor(Date.now() / 1000) + 3600,
      user: { id: "25e8b418-52e9-43be-8198-cfb00cae4c5b", app_metadata: {}, user_metadata: {}, aud: "authenticated" },
    }))
  })
  const common = {
    budget_paise: 9_000_000, venue_preference: "Radisson Blu", flexibility_notes: null,
    submitted_at: "2026-12-07T09:00:00Z",
  }
  const progress = { state: "FLAGGED_GAP", run_retryable: false, run_budget_exhausted: false, execution: { status: "done", can_resume: false } }
  await page.route(root, route => route.fulfill({ json: {
    ...progress, id, city: "Bengaluru", side: "dulha", previous_attempt_id: null,
    submissions: [
      { ...common, side: "dulha", minimum_guest_count: 90, guest_count: 150, functions: ["wedding", "reception"], required_functions: ["reception"] },
      { ...common, side: "dulhan", minimum_guest_count: 100, guest_count: 130, functions: ["wedding", "sangeet"], required_functions: [] },
    ],
    venue_reference: { name: "Radisson Blu", source: "https://example.com", vegetarian_paise: 265000, non_vegetarian_paise: 275000 },
  } }))
  await page.route(`${root}/snapshot`, route => route.fulfill({ json: {
    progress: { ...progress, round_number: null }, rounds: [], outcome: {
      state: "FLAGGED_GAP", outcome: { conflicting_constraints: ["venue"], explanation: "No full quote." },
      result_facts: { kind: "unpriced", minimum_guests: 100, maximum_guests: 130, required_functions: ["reception"], pricing: "incomplete", quotes: [] },
    },
  } }))
  await page.route(`${root}/attempts`, route => route.fulfill({ status: 201, json: { negotiation_id: next } }))
  await page.goto(`/negotiations/${id}/shared`)
  const proposal = page.getByRole("article").filter({ has: page.getByRole("heading", { name: "Venue prices are unavailable" }) })
  await expect(proposal.getByRole("status")).toHaveText("Attempt complete")
  await expect(proposal).toContainText("finished without a priced plan")
  await expect(proposal).toContainText("You can still review where both families agree.")
  await expect(page.locator(".loading-track")).toHaveCount(0)
  await expect(proposal).toContainText("100–130")
  await expect(proposal).toContainText("Start with Wedding")
  await expect(proposal).toContainText("Ask the other family to confirm Reception")
  await expect(proposal).toContainText("Price Sangeet separately")
  await expect(proposal).toContainText("₹2,65,000")
  await expect(proposal).toContainText("exceeds the combined budget by ₹85,000")
  await expect(proposal).not.toContainText("₹₹")
  await expect(proposal.getByRole("button", { name: "Download plan summary" })).toHaveCount(0)
  await expect(proposal.locator(".plan-celebration")).toHaveCount(0)
  await proposal.getByRole("button", { name: "Revise your choices" }).click()
  await expect(page).toHaveURL(new RegExp(`/negotiations/${next}$`))
})

test("a paused legacy run resumes and describes a hall-only result honestly", async ({ page }) => {
  const id = "68212ff9-3930-40ee-a9a8-b239ea979d84"
  const root = "**/api/v1/negotiations/" + id
  let resumed = false
  await page.addInitScript(() => {
    localStorage.setItem("sb-127-auth-token", JSON.stringify({
      access_token: "fixture-token", refresh_token: "fixture-refresh", expires_at: Math.floor(Date.now() / 1000) + 3600,
      user: { id: "25e8b418-52e9-43be-8198-cfb00cae4c5b", app_metadata: {}, user_metadata: {}, aud: "authenticated" },
    }))
  })
  const status = { state: "VENDOR_GROUNDING", run_retryable: true, run_budget_exhausted: false, round_number: null }
  const execution = { status: "stuck", can_resume: true }
  let release!: () => void
  const pending = new Promise<void>(resolve => { release = resolve })
  await page.route(root, async route => {
    await pending
    return route.fulfill({ json: {
      ...status, execution, id, city: "Bengaluru", side: "dulha", previous_attempt_id: null,
      submissions: [],
    } })
  })
  await page.route(root + "/snapshot", route => route.fulfill({ json: {
    progress: { ...status, run_retryable: !resumed, execution: resumed ? { status: "queued", can_resume: false } : execution },
    rounds: [], outcome: null,
  } }))
  await page.route(root + "/start", route => {
    resumed = true
    return route.fulfill({ status: 202, json: { state: "VENDOR_GROUNDING", run_id: id } })
  })
  await page.route(root + "/events", route => route.fulfill({
    contentType: "text/event-stream",
    body: [1,2].map(round_number => "event: round\ndata: " + JSON.stringify({
      round_number, proposal: {
        allocations_paise: { wedding: 25000000 }, dulha_contribution_paise: 12500000,
        dulhan_contribution_paise: 12500000, total_paise: 25000000, guest_count: 200,
        venue_type: "Celebration Park", cost_basis: "venue_rental",
      }, side_reactions: {}, mediator_note: "",
    }) + "\n\n").join("") + "event: outcome\ndata: " + JSON.stringify({
      state: "ACCEPTED",
      outcome: {
        allocations_paise: { wedding: 25000000 }, dulha_contribution_paise: 12500000,
        dulhan_contribution_paise: 12500000, total_paise: 25000000, guest_count: 200,
        venue_type: "Celebration Park", cost_basis: "venue_rental",
      },
      result_facts: {
        kind: "fit", minimum_guests: 180, maximum_guests: 200, required_functions: ["wedding"],
        pricing: "verified", quotes: [{ function: "wedding", source: "https://example.com/price", source_updated_at: "2026-12-12T00:00:00Z" }],
      },
    }) + "\n\n",
  }))
  await page.goto("/negotiations/" + id + "/shared")
  const line = page.getByRole("status").filter({ hasText: "Loading plan…" })
  await expect(line).toBeVisible()
  const logo = line.locator(".loading-logo")
  expect(await logo.evaluate(el => getComputedStyle(el, "::before").animationName)).toBe("gold-sweep")
  await page.emulateMedia({ reducedMotion: "reduce" })
  expect(await logo.evaluate(el => getComputedStyle(el, "::before").animationName)).toBe("none")
  release()
  await expect(line).toHaveCount(0)
  await expect(page.getByRole("heading", { name: "Negotiation paused" })).toBeVisible()
  await expect(page.getByRole("button", { name: "Download plan summary" })).toHaveCount(0)
  const started = Date.now()
  await page.getByRole("button", { name: "Resume negotiation" }).click()
  await expect(page.locator(".round-badge")).toHaveCount(1)
  expect(Date.now()-started).toBeGreaterThanOrEqual(5000)
  await expect(page.locator(".round-badge")).toHaveCount(2)
  expect(Date.now()-started).toBeGreaterThanOrEqual(12000)
  await expect(page.getByRole("heading", { name: "Venue rental fits" })).toBeVisible()
  await expect(page.getByRole("button", { name: "Download plan summary" })).toHaveCount(0)
  await expect(page.locator(".plan-celebration")).toHaveCount(0)
})

test("two verified families submit privately, watch a live negotiation, and start a fresh attempt", async ({ browser }) => {
  // This journey crosses signup, invitation, profile and password recovery screens.
  test.setTimeout(240_000)
  test.skip(!secret, "Set the local Supabase secret key for fixture cleanup")
  // Keep repeated local test runs from consuming the user's loopback rate limit.
  const [testNetwork, ownerAddress, guestAddress] = crypto.getRandomValues(new Uint8Array(3))
  const ownerContext = await browser.newContext({
    viewport: { width: 1280, height: 900 },
    extraHTTPHeaders: { "X-Forwarded-For": `198.18.${testNetwork}.${ownerAddress}` },
  })
  const guestContext = await browser.newContext({
    viewport: { width: 390, height: 844 }, isMobile: browser.browserType().name() !== "firefox", hasTouch: true,
    extraHTTPHeaders: { "X-Forwarded-For": `198.19.${testNetwork}.${guestAddress}` },
  })
  const owner = await ownerContext.newPage()
  const guest = await guestContext.newPage()
  const emails = [`owner-${crypto.randomUUID()}@example.com`, `guest-${crypto.randomUUID()}@example.com`]
  const admin = { apikey: secret! }
  let negotiationId = ""
  let successorId = ""
  let processing: Promise<unknown> | undefined
  try {
    await owner.goto("/signin")
    await signUp(owner, emails[0])
    await expect(owner.getByRole("heading", { name: "Your wedding plans" })).toBeVisible()
    await owner.getByRole("button", { name: "Dismiss walkthrough" }).click()
    await owner.reload()
    await expect(owner.getByRole("button", { name: "Dismiss walkthrough" })).toHaveCount(0)
    await owner.getByLabel("Your name").fill("Asha Rao")
    await owner.getByLabel("Wedding city").fill(`Mumbai browser ${crypto.randomUUID().slice(0, 8)}`)
    await owner.getByLabel("Your side").selectOption("dulhan")
    await expect(owner.getByText("Your link invites", { exact: false })).toContainText("Dulha’s side")
    const created = owner.waitForResponse(response => response.url().endsWith("/api/v1/negotiations") &&
      response.request().method() === "POST")
    await owner.getByRole("button", { name: "Create plan & invite family" }).click()
    const creation = await created
    expect(creation.ok()).toBeTruthy()
    negotiationId = (await creation.json()).negotiation.id
    const legacy = await fetch(`${supabase}/rest/v1/negotiations?id=eq.${negotiationId}`, {
      method: "PATCH", headers: { ...admin, "Content-Type": "application/json" }, body: JSON.stringify({ decision_version: 2 }),
    })
    expect(legacy.ok).toBeTruthy()
    await owner.reload()
    await expect(owner.getByRole("heading", { name: "Asha Rao" })).toBeVisible()
    await expect(owner.getByLabel("Invitation link")).toHaveValue(/\/join#token=[a-f0-9]{64}$/)
    const invite = await owner.getByLabel("Invitation link").inputValue()
    await owner.getByRole("button", { name: /Account for/ }).click()
    await owner.getByRole("button", { name: "Use dark theme" }).click()
    await expect(owner.locator("html")).toHaveAttribute("data-theme", "dark")

    await guest.goto(invite)
    await expect(guest).toHaveURL(/\/join$/)
    await expect(guest.getByText("Asha Rao invited you to Samjhauta.")).toBeVisible()
    await signUp(guest, emails[1])
    await expect(guest.getByRole("heading", { name: "Join the negotiation" })).toBeVisible()
    await expect(guest.getByText("This invitation is for", { exact: false })).toContainText("Dulha’s side")
    await guest.getByLabel("Your name").fill("Rohan Shah")
    await guest.getByRole("button", { name: "Accept invitation" }).click()
    await expect(guest.getByRole("heading", { name: "Rohan Shah" })).toBeVisible()
    const guestPlan = new URL(guest.url()).pathname
    await guest.getByRole("link", { name: "History" }).click()
    await expect(guest.getByRole("heading", { name: "Negotiation history" })).toBeVisible()
    await expect(guest.getByRole("link", { name: /Asha Rao/ })).toBeVisible()
    await guest.getByRole("button", { name: /Account for/ }).click()
    await guest.getByRole("link", { name: "Profile" }).click()
    await expect(guest.getByRole("heading", { name: "Your profile" })).toBeVisible()
    await guest.getByLabel("Display name").fill("Rohan Shah")
    await guest.getByLabel("Preferred side").selectOption("dulha")
    await expect(guest.locator(".profile-preview img")).toHaveAttribute("src", "/dulha-portrait.svg")
    await guest.getByLabel("Avatar").selectOption("dadi")
    await expect(guest.locator(".profile-preview img")).toHaveAttribute("src", "/mandap-art/dadi.jpg")
    await checkWidths(guest)
    await guest.getByLabel("Upload photo").setInputFiles("public/tour-poster.jpg")
    await expect(guest.locator(".profile-preview img")).toHaveAttribute("src", /^data:image\/jpeg/)
    await guest.getByRole("button", { name: "Save profile" }).click()
    await expect(guest.getByText("Profile saved.")).toBeVisible()
    await expect(guest.locator(".save-notice")).toHaveCount(0)
    await guest.reload()
    await expect(guest.locator(".profile-preview img")).toHaveAttribute("src", /^data:image\/jpeg/)
    expect(await guest.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await guest.goto(guestPlan)

    expect(await guest.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await submitSide(owner, "125000.05", "Family A hall")
    await expect(owner.getByText("Your submission was saved.")).toBeVisible()
    await expect(guest.getByText("The other family has submitted. It’s your turn.")).toBeVisible({ timeout: 15000 })
    await expect(guest.getByText("Family A hall", { exact: true })).toHaveCount(0)
    await expect(guest.getByLabel("Maximum contribution (₹)")).toHaveValue("")
    await submitSide(guest, "100000", "Family B hall", "120", "101")
    await expect(guest).toHaveURL(/\/shared$/)
    await expect(guest.getByRole("heading", { name: "Your shared negotiation" })).toBeVisible()
    await expect(guest.getByRole("heading", { name: "Your shared negotiation" })).toBeFocused()
    const cards = guest.locator(".family-card")
    await expect(cards).toHaveCount(2)
    await expect(cards.locator(".family-card-heading img")).toHaveCount(2)
    await expect(cards.filter({ hasText: "Rohan Shah" })).toContainText("Your family")
    expect(await guest.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await expect(guest.getByText("Family A hall", { exact: true })).toBeVisible()
    await expect(guest.getByText("₹1,25,000.05", { exact: true })).toBeVisible()
    await expect(guest.getByRole("button", { name: "Save submission" })).toHaveCount(0)
    await expect(owner).toHaveURL(/\/shared$/, { timeout: 22000 })
    await expect(owner.getByText("Family B hall", { exact: true })).toBeVisible()
    await expect(owner.getByRole("button", { name: "Save changes" })).toHaveCount(0)

    const transcript = guest.getByRole("region", { name: "Negotiation transcript" })
    await expect(transcript.getByRole("heading", { name: "Queued for review" })).toBeVisible({ timeout: 10000 })
    await expect(transcript.locator(".loading-logo")).toBeVisible()
    const root = new URL("../../", import.meta.url)
    const venv = fileURLToPath(new URL(process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python", root))
    const python = process.env.SAMJHAUTA_TEST_PYTHON || (existsSync(venv) ? venv : "python")
    const run = promisify(execFile)
    processing = run(python, ["-m", "supabase.tests.browser_worker", negotiationId], { cwd: fileURLToPath(root), timeout: 45000 })
    await processing
    await expect(transcript.getByRole("heading", { name: "The guest counts don’t overlap" })).toBeVisible()
    await expect(owner.getByRole("heading", { name: "The guest counts don’t overlap" })).toBeVisible()
    await expect(transcript.getByText("One family needs at least 101 guests and the other allows at most 100.")).toBeVisible()
    await guest.reload()
    await expect(transcript.getByRole("heading", { name: "The guest counts don’t overlap" })).toBeVisible()
    await expect(transcript.locator(".round-badge")).toHaveCount(0)
    await transcript.getByText("Feedback and sharing").click()
    await transcript.getByRole("button", { name: "Yes" }).click()
    await expect(transcript.getByText("Thanks for your feedback.")).toBeVisible()
    await guest.getByRole("button", { name: "Revise your choices" }).click()
    await expect(guest.getByRole("link", { name: "View previous attempt" })).toHaveAttribute("href", `/negotiations/${negotiationId}`)
    successorId = new URL(guest.url()).pathname.split("/").at(-1)!
    await expect(guest.getByLabel("Maximum contribution (₹)")).toHaveValue("100000")
    await expect(guest.getByLabel("Venue preference", { exact: true })).toHaveValue("Family B hall")
    await owner.goto(`/negotiations/${successorId}`)
    await expect(owner.getByLabel("Maximum contribution (₹)")).toHaveValue("125000.05")
    await expect(owner.getByLabel("Venue preference", { exact: true })).toHaveValue("Family A hall")
    await guest.getByLabel("Venue preference", { exact: true }).fill("Family B revised hall")
    await guest.getByRole("button", { name: "Save submission", exact: true }).click()
    await expect(guest.getByRole("status")).toContainText("Your submission was saved.")
    await expect(owner.getByText("Family B revised hall", { exact: true })).toHaveCount(0)

    await owner.getByRole("button", { name: /Account for/ }).click()
    await owner.getByRole("button", { name: "Sign out", exact: true }).click()
    await owner.getByRole("button", { name: "Forgot password?" }).click()
    await owner.getByLabel("Email address").fill(emails[0])
    await owner.getByRole("button", { name: "Send reset code" }).click()
    await expect(owner.getByRole("heading", { name: "Enter your reset code" })).toBeVisible()
    const resetCode = await emailCode(emails[0], "Reset your Samjhauta password")
    await owner.getByLabel("Verification code").fill(`${resetCode.slice(0, 3)} ${resetCode.slice(3)}`)
    await owner.getByRole("button", { name: "Verify reset code" }).click()
    await expect(owner.getByRole("heading", { name: "Choose a new password" })).toBeVisible()
    await owner.getByLabel("New password", { exact: true }).fill(replacement)
    await owner.getByRole("checkbox", { name: "Confirm the password change for this account" }).check()
    await owner.getByRole("button", { name: "Update password" }).click()
    await expect(owner.getByRole("status")).toContainText("Password updated.")
    await owner.getByLabel("Email address").fill(emails[0])
    await owner.getByLabel("Password", { exact: true }).fill(replacement)
    await owner.getByRole("button", { name: "Sign in", exact: true }).click()
    await expect(owner.getByRole("heading", { name: "Welcome, Asha" })).toBeVisible()
    await expect(owner.locator(".plans-list").getByRole("link", { name: /Mumbai/ })).toHaveCount(2)

    await guest.goto(`/negotiations/${negotiationId}/shared`)
    await guest.getByRole("button", { name: "Download plan PDF" }).click()
    const fileReady = guest.waitForEvent("download")
    await guest.getByRole("button", { name: "Download PDF" }).click()
    const file = await fileReady
    expect(file.suggestedFilename()).toBe("samjhauta_between_Rohan_Shah_and_Asha_Rao.pdf")
    expect((await readFile(await file.path())).subarray(0, 5).toString()).toBe("%PDF-")

    await guest.getByRole("button", { name: "Delete negotiation" }).click()
    await guest.getByRole("button", { name: "Cancel", exact: true }).click()
    await expect(guest.getByRole("heading", { name: "Your shared negotiation" })).toBeVisible()
    await guest.getByRole("button", { name: "Delete negotiation" }).click()
    await guest.getByRole("button", { name: "Confirm deletion" }).click()
    await expect(guest.getByRole("heading", { name: "Welcome, Rohan" })).toBeVisible()
    await expect(guest.locator(".plans-list").getByRole("link", { name: /Mumbai/ })).toHaveCount(1)
    await owner.goto(`/negotiations/${negotiationId}/shared`)
    await expect(owner.getByRole("alert")).toContainText("Negotiation unavailable.")
  } finally {
    await processing?.catch(() => {})
    await Promise.all([ownerContext.close(), guestContext.close()])
    if (successorId) await fetch(`${supabase}/rest/v1/negotiations?id=eq.${successorId}`, { headers: admin, method: "DELETE" })
    if (negotiationId) await fetch(`${supabase}/rest/v1/negotiations?id=eq.${negotiationId}`, { headers: admin, method: "DELETE" })
    const response = await fetch(`${supabase}/auth/v1/admin/users?per_page=1000`, { headers: admin })
    if (response.ok) {
      const { users } = await response.json()
      await Promise.all(users.filter((user: { email: string }) => emails.includes(user.email))
        .map((user: { id: string }) => fetch(`${supabase}/auth/v1/admin/users/${user.id}`, { headers: admin, method: "DELETE" })))
    }
  }
})

for (const scenario of ["first", "edit", "retry"]) test("both families accept a full-budget proposal via " + scenario, async ({ browser }, testInfo) => {
  test.setTimeout(150_000)
  const acceptedRound = scenario === "first" ? 1 : 2
  test.skip(!secret, "Use the isolated local Supabase stack")
  const [a, b] = crypto.getRandomValues(new Uint8Array(2))
  const ownerContext = await browser.newContext({ viewport: { width: 1280, height: 900 }, extraHTTPHeaders: { "X-Forwarded-For": "198.18." + a + "." + b } })
  const guestContext = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: browser.browserType().name() !== "firefox", hasTouch: true, extraHTTPHeaders: { "X-Forwarded-For": "198.19." + a + "." + b } })
  const owner = await ownerContext.newPage()
  const guest = await guestContext.newPage()
  const emails = ["wedding-owner-" + crypto.randomUUID() + "@example.com", "wedding-guest-" + crypto.randomUUID() + "@example.com"]
  const admin = { apikey: secret! }
  const project = new URL("../../", import.meta.url)
  const venv = fileURLToPath(new URL(process.platform === "win32" ? ".venv/Scripts/python.exe" : ".venv/bin/python", project))
  const python = process.env.SAMJHAUTA_TEST_PYTHON || (existsSync(venv) ? venv : "python")
  let id = ""
  async function work(round: number) {
    await promisify(execFile)(python, ["-m", "supabase.tests.browser_worker", id, String(round)], { cwd: fileURLToPath(project), timeout: 30000 })
  }
  async function enter(page: Page, city: string, venue: string, functionName: string, budget: string, low: string, high: string, hall: string) {
    await page.getByLabel("Maximum contribution (₹)").fill(budget)
    await page.getByRole("checkbox", { name: functionName, exact: true }).check()
    await page.getByRole("checkbox", { name: functionName + " is required", exact: true }).check()
    await page.getByLabel("Minimum count").fill(low)
    await page.getByLabel("Maximum guests").fill(high)
    await page.getByLabel("Preferred city").fill(city)
    await page.getByLabel("Venue preference", { exact: true }).fill(venue)
    await page.getByText("Enter your own quotes or costs (optional)").click()
    await page.getByLabel("Venue rental per function (₹)").fill(hall)
    await page.getByRole("button", { name: "Save submission", exact: true }).click()
  }
  async function confirm(page: Page) {
    await page.getByRole("checkbox", { name: /I reviewed the full budget/ }).check()
    await page.getByRole("button", { name: "Accept this proposal" }).click()
  }
  try {
    await owner.goto("/signin")
    await signUp(owner, emails[0])
    await expect(owner.getByRole("heading", { name: "Your wedding plans" })).toBeVisible()
    await owner.goto("/")
    const account = owner.getByRole("button", { name: /Account for/ })
    await account.click()
    await expect(owner.getByRole("link", { name: "Your profile" })).toBeVisible()
    await expect(owner.getByText(emails[0], { exact: true })).toBeVisible()
    await owner.keyboard.press("Escape")
    await expect(account).toBeFocused()
    await expect(owner.getByRole("link", { name: "Sign in", exact: true })).toHaveCount(0)
    await owner.getByRole("link", { name: "Open your plans" }).click()
    await owner.getByLabel("Your name").fill("Dulhan Test")
    await owner.getByLabel("Wedding city").fill("Bengaluru browser " + crypto.randomUUID().slice(0, 8))
    await owner.getByLabel("Your side").selectOption("dulhan")
    const created = owner.waitForResponse(response => response.url().endsWith("/api/v1/negotiations") && response.request().method() === "POST")
    await owner.getByRole("button", { name: "Create plan & invite family" }).click()
    id = (await (await created).json()).negotiation.id
    const invite = await owner.getByLabel("Invitation link").inputValue()
    await guest.goto(invite)
    await signUp(guest, emails[1])
    await guest.getByLabel("Your name").fill("Dulha Test")
    await guest.getByRole("button", { name: "Accept invitation" }).click()
    await enter(owner, "Bengaluru", "Lantern Gardens", "Wedding", "400000", "80", "150", "60000")
    await expect(guest.getByText("The other family has submitted. It’s your turn.")).toBeVisible()
    await expect(guest.getByText("Lantern Gardens", { exact: true })).toHaveCount(0)
    await enter(guest, "Mumbai", "Harbour Hall", "Reception", "700000", "110", "200", "45000")
    await expect(guest.getByRole("heading", { name: "Dulha Test & Dulhan Test" })).toBeVisible()
    const roundOne = Date.now()
    await work(1)
    await expect(guest.getByText(/Round 1 · Comparing your priorities/)).toBeVisible()
    const first = guest.getByRole("article").filter({ has: guest.getByRole("heading", { name: "First proposal" }) })
    await expect(first).toContainText("contribution limits, preferred cities, preferred venues, guest ranges, required functions.")
    await expect(first.locator(".budget-lines")).toBeHidden()
    await expect(first).toContainText("Entered by a family")
    await expect(first).toContainText("per guest per meal")
    await expect(first).toContainText("₹7,02,100")
    await expect(first.getByRole("heading", { name: "Your decision" })).toBeVisible()
    expect(Date.now() - roundOne).toBeGreaterThanOrEqual(5000)
    await checkWidths(guest)
    await guest.screenshot({ path: testInfo.outputPath("first-proposal-mobile.png"), fullPage: true })
    if (scenario === "first") {
      await guest.getByText("What if we change the guest list?").click()
      await checkWidths(guest)
      await guest.getByLabel("Try a lower meal quote").selectOption("10")
      await expect(guest.locator(".sim-total")).toContainText("saved")
      await guest.getByText("Compare the two venue quotes").click()
      await expect(guest.locator(".simulator")).toContainText("Harbour Hall saves ₹30,000")
      await guest.getByLabel("Try a lower meal quote").selectOption("0")
      await guest.getByRole("button", { name: "Try 135 guests" }).click()
      await expect(guest.locator(".sim-total")).toContainText("saved")
      await guest.locator(".simulator").getByText("Planning in Mumbai").click()
      await expect(guest.locator(".simulator")).toContainText("Panjiwadi")
      await guest.getByRole("button", { name: "Review 135 as my maximum" }).click()
      await expect(guest.getByLabel("Maximum guests")).toHaveValue("135")
      await expect(first.locator(".round-total")).toHaveText("₹7,02,100")
      await guest.getByText("Edit my terms or costs").click()
      await guest.getByText("What if we change the guest list?").click()
      await expect(guest.locator(".presence")).toContainText("is here", { timeout: 18000 })
      await guest.locator(".poll summary").click()
      emails.push("relative-" + crypto.randomUUID() + "@example.com")
      await guest.getByLabel("Relative’s name").fill("Kavya")
      await guest.getByLabel("Relative’s email").fill(emails[2])
      await guest.getByRole("button", { name: "Create voting link" }).click()
      await expect(guest.locator(".guest-list")).toContainText("Pending")
      await checkWidths(guest)
      const link = await guest.getByLabel("Family voting link").inputValue()
      const voter = await browser.newPage({ viewport: {width: 360, height: 800} })
      try {
        await voter.goto(link)
        await expect(voter.getByRole("heading", { name: "Sign in to vote" })).toBeVisible()
        await signUp(voter, emails[2])
        await expect(voter.getByText("Dulha Test invited you to vote")).toBeVisible()
        await expect(voter.getByRole("navigation", { name: "Your workspace" })).toHaveCount(0)
        await expect(voter.getByText("Go to my plans")).toHaveCount(0)
        await expect(voter.getByRole("heading", { name: "Family vote" })).toBeVisible()
        await expect(voter.locator("main")).not.toContainText("₹")
        await checkWidths(voter)
        await voter.getByRole("button", { name: "Suggest changes" }).click()
        await expect(voter.getByRole("status").filter({ hasText: "Vote recorded" })).toBeVisible()
        await expect(guest.locator(".guest-list")).toContainText("Voted", { timeout: 18000 })
        await voter.getByRole("button", { name: "Change my vote" }).click()
        await voter.getByRole("button", { name: "Works for me" }).click()
        await expect(guest.locator(".poll-counts")).toContainText("1 in favour", { timeout: 18000 })
        await expect(guest.locator(".poll-counts")).toContainText("0 suggest changes")
        await guest.getByText("Revoke link and clear votes").click()
        await expect(guest.getByText("Create voting link")).toBeVisible()
        await voter.reload()
        await expect(voter.getByRole("alert")).toContainText("closed or unavailable")
      } finally { await voter.close() }
    }
    await expect(first.locator(".decision-pair")).toContainText("Your turn")
    await first.getByText(/^Review costs/).click()
    await expect(first.getByRole("region", { name: "Full wedding budget" }).locator(".budget-lines > li")).toHaveCount(6)
    await expect(first.getByText("Where the money goes")).toBeVisible()
    await first.getByText(/^Review costs/).click()
    await expect(guest.getByRole("button", { name: "Accept this proposal" })).toBeDisabled()
    await confirm(guest)
    await expect(guest.getByRole("status").filter({ hasText: "Your response is saved." })).toBeVisible()
    await expect(guest.getByRole("heading", { name: "Wedding plan confirmed by both families" })).toHaveCount(0)
    if (acceptedRound === 1) {
      await confirm(owner)
    } else {
      await expect(owner.getByRole("button", { name: "Retry round" })).toBeVisible()
      if (scenario === "retry") {
        await owner.getByRole("button", { name: "Retry round" }).click()
      } else {
        await owner.getByText("Edit my terms or costs").click()
        await owner.getByLabel("Maximum guests").fill("140")
        await owner.getByRole("button", { name: "Send revised terms" }).click()
      }
      await expect(owner.getByText(/Comparing a counterproposal|Proposal queued/)).toBeVisible()
      const roundTwo = Date.now()
      await work(2)
      await expect(owner.getByRole("heading", { name: "Counterproposal" })).toBeVisible()
      await expect(guest.getByRole("heading", { name: "Counterproposal" })).toBeVisible()
      expect(Date.now() - roundTwo).toBeGreaterThanOrEqual(7000)
      if (scenario === "edit") await expect(guest.locator(".round-total")).toContainText("₹6,07,700")
      await expect(guest.getByRole("region", { name: "Earlier proposals" })).toContainText("Round 1")
      await expect(guest.getByRole("button", { name: "Download plan summary" })).toHaveCount(0)
      await confirm(owner)
      await expect(owner.getByRole("status").filter({ hasText: "Your response is saved." })).toBeVisible()
      await confirm(guest)
    }
    for (const page of [owner, guest])
      await expect(page.getByRole("heading", { name: "Wedding plan confirmed by both families" })).toBeVisible()
    await expect(guest.locator(".plan-celebration")).toHaveCount(1)
    const download = guest.waitForEvent("download")
    await guest.getByRole("button", { name: "Download plan PDF" }).click()
    await guest.getByRole("button", { name: "Download PDF" }).click()
    expect((await download).suggestedFilename()).toBe("samjhauta_between_Dulha_Test_and_Dulhan_Test.pdf")
    await expect(guest.getByText("both accepted round " + acceptedRound, { exact: false })).toBeVisible()
    expect((await readFile(await (await download).path())).subarray(0, 5).toString()).toBe("%PDF-")
    await owner.getByRole("button", { name: /Account for/ }).click()
    await owner.getByRole("button", { name: "Sign out", exact: true }).click()
    await owner.goto("/")
    await expect(owner.getByRole("navigation", { name: "Main navigation" }).getByRole("link", { name: "Sign in" })).toBeVisible()
    await expect(owner.getByRole("link", { name: "Your profile" })).toHaveCount(0)
  } finally {
    await Promise.all([ownerContext.close(), guestContext.close()])
    if (id) await fetch(supabase + "/rest/v1/negotiations?id=eq." + id, { headers: admin, method: "DELETE" })
    const response = await fetch(supabase + "/auth/v1/admin/users?per_page=1000", { headers: admin })
    if (response.ok) {
      const { users } = await response.json()
      await Promise.all(users.filter((user: { email: string }) => emails.includes(user.email))
        .map((user: { id: string }) => fetch(supabase + "/auth/v1/admin/users/" + user.id, { headers: admin, method: "DELETE" })))
    }
  }
})

test("logo, true black theme and flexible layouts across viewports", async ({ page }) => {
  await page.goto("/signup")
  await expect(page.locator('link[rel="icon"]')).toHaveAttribute("href", "/samjhauta.svg")
  await page.getByRole("button", { name: "Use dark theme" }).click()
  await expect(page.locator("body")).toHaveCSS("background-color", "rgb(0, 0, 0)")
  for (const path of ["/signup", "/"]) {
    await page.goto(path)
    await expect(page.locator("h1")).toBeVisible()
    await checkWidths(page)
  }
})

test("restricted browser storage does not block navigation", async ({ page }) => {
  await page.addInitScript(() => {
    for (const key of ["localStorage", "sessionStorage"]) {
      Object.defineProperty(window, key, { get() { throw new DOMException("Blocked", "SecurityError") } })
    }
  })
  await page.goto("/")
  await page.getByRole("link", { name: "Start a wedding plan" }).first().click()
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible()
  await page.getByRole("button", { name: "Use dark theme" }).click()
  await expect(page.getByRole("button", { name: "Use light theme" })).toBeVisible()
})
