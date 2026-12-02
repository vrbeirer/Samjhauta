import { expect, test, type Page } from "@playwright/test"

const supabase = "http://127.0.0.1:54321"
const mailpit = "http://127.0.0.1:54324"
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
    code = /\b[0-9]{6}\b/.exec(`${mail.Text ?? ""} ${mail.HTML ?? ""}`)?.[0] ?? ""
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

async function submitSide(page: Page, budget: string, venue: string) {
  await page.getByLabel("Maximum contribution (₹)").fill(budget)
  await page.getByRole("checkbox", { name: "Wedding", exact: true }).check()
  await page.getByRole("checkbox", { name: "Wedding is required" }).check()
  await page.getByLabel("Preferred count").fill("100")
  await page.getByLabel("Minimum count").fill("75")
  await page.getByLabel(/Venue preference in/).fill(venue)
  await page.getByRole("button", { name: "Save submission", exact: true }).click()
}

test("the public homepage works at mobile width with reduced motion", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await page.emulateMedia({ reducedMotion: "reduce" })
  await page.goto("/")
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(/Two families\.\s*One wedding\./)
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
  const hero = page.getByRole("img", { name: /Two hands beside marigolds/ })
  await expect.poll(() => hero.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0)
  await expect(page.locator(".hero-photo")).toHaveCSS("animation-name", "none")
  await page.getByRole("button", { name: "Set your own priorities" }).click()
  await expect(page.getByRole("button", { name: "Set your own priorities" })).toHaveAttribute("aria-expanded", "true")
  const planning = page.getByRole("img", { name: /Two open notebooks/ })
  await expect.poll(() => planning.evaluate((image: HTMLImageElement) => image.naturalWidth)).toBeGreaterThan(0)
  await page.getByText("Who can see our budget?", { exact: true }).click()
  await expect(page.getByText(/Before both submissions are saved, only your side/)).toBeVisible()
  await page.getByRole("link", { name: "Start a wedding plan" }).first().click()
  await expect(page).toHaveURL(/\/signup$/)
  await expect(page.getByRole("heading", { name: "Create your account" })).toBeVisible()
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

test("two separately verified families submit privately and unlock together", async ({ browser }) => {
  test.skip(!secret, "Set the local Supabase secret key for fixture cleanup")
  const ownerContext = await browser.newContext({ viewport: { width: 1280, height: 900 } })
  const guestContext = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
  const owner = await ownerContext.newPage()
  const guest = await guestContext.newPage()
  const emails = [`owner-${crypto.randomUUID()}@example.com`, `guest-${crypto.randomUUID()}@example.com`]
  const admin = { apikey: secret! }
  let negotiationId = ""
  try {
    await owner.goto("/signin")
    await signUp(owner, emails[0])
    await expect(owner.getByRole("heading", { name: "Your negotiations" })).toBeVisible()
    await owner.getByLabel("Wedding city").fill("Mumbai")
    await owner.getByLabel("Your side").selectOption("dulhan")
    const created = owner.waitForResponse(response => response.url().endsWith("/api/v1/negotiations") &&
      response.request().method() === "POST")
    await owner.getByRole("button", { name: "Create negotiation" }).click()
    const creation = await created
    expect(creation.ok()).toBeTruthy()
    negotiationId = (await creation.json()).negotiation.id
    await expect(owner.getByRole("heading", { name: "Dulhan’s side" })).toBeVisible()
    await expect(owner.getByLabel("Invitation link")).toHaveValue(/\/join#token=[a-f0-9]{64}$/)
    const invite = await owner.getByLabel("Invitation link").inputValue()
    await owner.getByRole("button", { name: "Use dark theme" }).click()
    await expect(owner.locator("html")).toHaveAttribute("data-theme", "dark")

    await guest.goto(invite)
    await expect(guest).toHaveURL(/\/join$/)
    await signUp(guest, emails[1])
    await expect(guest.getByRole("heading", { name: "Join the negotiation" })).toBeVisible()
    await guest.getByRole("button", { name: "Accept invitation" }).click()
    await expect(guest.getByRole("heading", { name: "Dulha’s side" })).toBeVisible()
    expect(await guest.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await submitSide(owner, "125000.05", "Family A hall")
    await expect(owner.getByRole("status")).toContainText("Your submission was saved.")
    await guest.getByRole("button", { name: "Refresh status" }).click()
    await expect(guest.getByText("Family A hall", { exact: true })).toHaveCount(0)
    await expect(guest.getByLabel("Maximum contribution (₹)")).toHaveValue("")
    await submitSide(guest, "100000", "Family B hall")
    await expect(guest.getByText("Family A hall", { exact: true })).toBeVisible()
    await expect(guest.getByText("₹1,25,000.05", { exact: true })).toBeVisible()
    await expect(guest.getByRole("button", { name: "Save submission" })).toHaveCount(0)
    await owner.getByRole("button", { name: "Refresh status" }).click()
    await expect(owner.getByText("Family B hall", { exact: true })).toBeVisible()
    await expect(owner.getByRole("button", { name: "Save changes" })).toHaveCount(0)

    await owner.getByRole("button", { name: "Sign out", exact: true }).click()
    await owner.getByRole("button", { name: "Forgot password?" }).click()
    await owner.getByLabel("Email address").fill(emails[0])
    await owner.getByRole("button", { name: "Send reset code" }).click()
    await expect(owner.getByRole("heading", { name: "Enter your reset code" })).toBeVisible()
    await owner.getByLabel("Verification code").fill(await emailCode(emails[0], "Reset your Samjhauta password"))
    await owner.getByRole("button", { name: "Verify reset code" }).click()
    await expect(owner.getByRole("heading", { name: "Choose a new password" })).toBeVisible()
    await owner.getByLabel("New password", { exact: true }).fill(replacement)
    await owner.getByRole("checkbox", { name: "Confirm the password change for this account" }).check()
    await owner.getByRole("button", { name: "Update password" }).click()
    await expect(owner.getByRole("status")).toContainText("Password updated.")
    await owner.getByLabel("Email address").fill(emails[0])
    await owner.getByLabel("Password", { exact: true }).fill(replacement)
    await owner.getByRole("button", { name: "Sign in", exact: true }).click()
    await expect(owner.getByRole("heading", { name: "Your negotiations" })).toBeVisible()
    await expect(owner.getByRole("link", { name: /Mumbai/ })).toBeVisible()
  } finally {
    await Promise.all([ownerContext.close(), guestContext.close()])
    if (negotiationId) await fetch(`${supabase}/rest/v1/negotiations?id=eq.${negotiationId}`, { headers: admin, method: "DELETE" })
    const response = await fetch(`${supabase}/auth/v1/admin/users?per_page=1000`, { headers: admin })
    if (response.ok) {
      const { users } = await response.json()
      await Promise.all(users.filter((user: { email: string }) => emails.includes(user.email))
        .map((user: { id: string }) => fetch(`${supabase}/auth/v1/admin/users/${user.id}`, { headers: admin, method: "DELETE" })))
    }
  }
})
