import type { Session, SupabaseClient } from "@supabase/supabase-js"
import { ArrowLeft, ArrowRight, Check, LockKeyhole } from "lucide-react"
import { useState, type FormEvent } from "react"
import { sideName, type InvitePreview } from "./api"
import { Button, ErrorMessage, Input } from "./ui"
import { LoadingLogo, Flower, WeddingScene } from "./wedding-art"

type Mode = "signin" | "signup" | "verify" | "recover" | "recover-code" | "reset"
export const resetKey = "samjhauta.password-recovery"

const titles: Record<Mode, string> = {
  signin: "Welcome back",
  signup: "Create your account",
  verify: "Verify your email",
  recover: "Reset your password",
  "recover-code": "Enter your reset code",
  reset: "Choose a new password",
}
const actions: Record<Mode, string> = {
  signin: "Sign in",
  signup: "Create account",
  verify: "Verify email",
  recover: "Send reset code",
  "recover-code": "Verify reset code",
  reset: "Update password",
}

function authError(error: unknown) {
  if (typeof error !== "object" || !error) return "We couldn’t connect. Try again."
  const { code, message } = error as { code?: string; message?: string }
  if (/permanent email|disposable/i.test(message ?? "")) return "Use a permanent email address to sign up."
  switch (code) {
    case "invalid_credentials": return "Check your email and password and try again."
    case "otp_expired": return "This code is invalid or expired. Request a new one."
    case "over_email_send_rate_limit":
    case "over_request_rate_limit": return "Wait a moment before trying again."
    case "weak_password": return "Choose a stronger password with at least eight characters."
    case "same_password": return "Choose a password you haven’t just used."
    case "user_already_exists": return "That address already has an account. Sign in to continue."
    case "email_exists": return "That address already has an account. Sign in to continue."
    default: return "We couldn’t complete that request. Try again."
  }
}

export function AuthSuccess({ children }: { children: string }) {
  return <p role="status" className="auth-success"><span><Check size={16} aria-hidden="true" /></span>{children}</p>
}

export function AuthView({ client, invited, invitation, session, onReset, onSignedIn, callbackError, startWithSignup }: {
  client: SupabaseClient
  invited: boolean
  invitation: InvitePreview | null
  session: Session | null
  onReset: (active: boolean) => void
  onSignedIn: () => void
  callbackError: string
  startWithSignup: boolean
}) {
  const [mode, setMode] = useState<Mode>(session && sessionStorage.getItem(resetKey) ? "reset" : startWithSignup ? "signup" : "signin")
  const [email, setEmail] = useState("")
  const [error, setError] = useState(callbackError)
  const [notice, setNotice] = useState("")
  const [busy, setBusy] = useState(false)
  const needsCode = mode === "verify" || mode === "recover-code"
  const needsPassword = mode === "signin" || mode === "signup" || mode === "reset"

  function changeMode(next: Mode) {
    setMode(next)
    setError("")
    setNotice("")
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    const address = email.trim()
    const password = String(data.get("password") ?? "")
    const code = String(data.get("code") ?? "").normalize("NFKC").replace(/[\s-]/g, "")
    setBusy(true)
    setError("")
    setNotice("")
    try {
      if (mode === "signin") {
        const result = await client.auth.signInWithPassword({ email: address, password })
        if (result.error?.code === "email_not_confirmed") {
          changeMode("verify")
          setNotice("Enter your signup code, or request a new one below.")
        } else if (result.error) {
          throw result.error
        } else {
          onSignedIn()
        }
      } else if (mode === "signup") {
        const { data, error } = await client.auth.signUp({ email: address, password })
        if (error) throw error
        if (data.user?.identities?.length === 0) {
          changeMode("signin")
          setError("That address already has an account. Sign in with Google or use your password.")
          return
        }
        if (data.session) {
          onSignedIn()
          return
        }
        changeMode("verify")
        setNotice("Verification code requested. Check your inbox and spam folder.")
      } else if (mode === "recover") {
        const { error } = await client.auth.resetPasswordForEmail(address)
        if (error) throw error
        changeMode("recover-code")
        setNotice("If this email has an account, a reset code is on its way.")
      } else if (needsCode) {
        if (!/^[0-9]{6,10}$/.test(code)) {
          setError("Enter the full numeric code from your latest email.")
          return
        }
        const recovering = mode === "recover-code"
        if (recovering) onReset(true)
        const { data, error } = await client.auth.verifyOtp({
          email: address, token: code, type: recovering ? "recovery" : "signup",
        })
        if (error || !data.session) {
          if (recovering) onReset(false)
          throw error ?? new Error("Missing session")
        }
        if (recovering) {
          changeMode("reset")
          setNotice("Reset code verified.")
        } else {
          onSignedIn()
        }
      } else if (mode === "reset") {
        if (!session || data.get("confirm") !== "on") return
        const { error } = await client.auth.updateUser({ password })
        if (error) throw error
        // End the recovery session so subsequent access uses the new credential.
        const result = await client.auth.signOut({ scope: "local" })
        if (result.error) throw result.error
        changeMode("signin")
        setNotice("Password updated. Sign in with your new password.")
        onReset(false)
      }
    } catch (error) {
      if (mode === "recover-code") onReset(false)
      setError(authError(error))
    } finally {
      setBusy(false)
    }
  }

  async function resend() {
    setBusy(true)
    setError("")
    setNotice("")
    try {
      const result = mode === "verify"
        ? await client.auth.resend({ type: "signup", email: email.trim() })
        : await client.auth.resetPasswordForEmail(email.trim())
      if (result.error) throw result.error
      setNotice(mode === "verify" ? "Check your inbox and spam folder for the new code."
        : "If this email has an account, a new reset code is on its way.")
    } catch (error) {
      setError(authError(error))
    } finally {
      setBusy(false)
    }
  }

  async function google() {
    setBusy(true)
    setError("")
    try {
      if (location.pathname === "/vote") sessionStorage.setItem("samjhauta.vote-return", "1")
      const { error } = await client.auth.signInWithOAuth({
        provider: "google",
        options: { redirectTo: `${location.origin}/auth/callback` },
      })
      if (error) throw error
    } catch {
      setError("Google sign in is unavailable. Try signing in with email.")
      setBusy(false)
    }
  }

  const voting = location.pathname === "/vote"
  const signedOut = mode === "signin" || mode === "signup"
  return (
    <div className={voting ? "auth-layout vote-auth" : "auth-layout"}>
      {!voting && <section className="auth-sidebar" aria-label="About Samjhauta">
        <WeddingScene className="auth-art" />
        <div className="auth-story">
          <h2>Two families.<br />One wedding.</h2>
          <p><LockKeyhole size={16} aria-hidden="true" /> Your submission is private until both families have saved theirs.</p>
        </div>
      </section>}
      <section className="auth-panel">
        <div className="stack">
          {invited && <div className="notice">
            <p>{invitation?.host_name ? <><strong>{invitation.host_name}</strong> invited you to Samjhauta.</> : "You’re invited to Samjhauta."}</p>
            {invitation && <p className="caption">Your role: {sideName[invitation.side]}</p>}
          </div>}
          <Flower className="auth-mobile-motif" />
          <h1>{voting && signedOut ? mode === "signin" ? "Sign in to vote" : "Create an account to vote" : titles[mode]}</h1>
          <p className="muted">
            {needsCode ? <>Enter the full code sent to <strong>{email}</strong>.</>
              : mode === "reset" ? <>Update the password for <strong>{session?.user.email}</strong>.</>
              : mode === "recover" ? "Enter your account email to receive a reset code."
              : voting ? "Use the email your family invited. You’ll go straight to the vote."
              : invited ? "Sign in or create an account to accept your invitation."
              : "Use your account to open your family’s wedding workspace."}
          </p>
        </div>
        {signedOut && <>
          <Button type="button" variant="outline" onClick={google} disabled={busy} className="google-signin"><img src="/google-g.png" alt="" width="18" height="18" /> Continue with Google</Button>
          <div className="divider"><span>or use email</span></div>
        </>}
        <form key={mode} onSubmit={submit} className="stack">
          {!needsCode && mode !== "reset" && <label>Email address
            <Input type="email" autoComplete="email" required value={email} onChange={event => setEmail(event.target.value)} />
          </label>}
          {needsPassword && <div className="field-with-hint">
            <label>{mode === "reset" ? "New password" : "Password"}
              <Input name="password" type="password" autoComplete={mode === "signin" ? "current-password" : "new-password"}
                aria-describedby={mode === "signin" ? undefined : "password-hint"}
                minLength={mode === "signin" ? undefined : 8} required />
            </label>
            {mode !== "signin" && <small id="password-hint">At least eight characters.</small>}
          </div>}
          {needsCode && <label>Verification code
            <Input name="code" className="auth-code" autoComplete="one-time-code" inputMode="numeric" required />
          </label>}
          {mode === "reset" && <label className="check"><input name="confirm" type="checkbox" required /> Confirm the password change for this account</label>}
          <ErrorMessage error={error} />
          {notice && <AuthSuccess>{notice}</AuthSuccess>}
          <Button type="submit" disabled={busy || (mode === "reset" && !session)}>
            {busy ? "Please wait…" : actions[mode]} {busy ? <LoadingLogo /> : <ArrowRight size={16} aria-hidden="true" />}
          </Button>
        </form>
        {mode !== "reset" && <div className="auth-links">
          {mode === "signin" ? <>
            <button type="button" onClick={() => changeMode("signup")}>Create an account</button>
            <button type="button" onClick={() => changeMode("recover")}>Forgot password?</button>
          </> : <>
            <button type="button" disabled={busy} onClick={() => changeMode("signin")}><ArrowLeft size={14} aria-hidden="true" /> Back to sign in</button>
            {needsCode && <button type="button" onClick={resend} disabled={busy}>Send a new code</button>}
          </>}
        </div>}
      </section>
    </div>
  )
}
