import { Moon, Sun } from "lucide-react"
import { lazy, Suspense, useCallback, useEffect, useState } from "react"
import type { Session } from "@supabase/supabase-js"
import { apiUrl, authClient, type InvitePreview, type Side } from "./api"
import { AuthSuccess, AuthView, resetKey } from "./auth"
import { FamilyBallot, ballotKey } from "./family-room"
import { Brand } from "./brand"
import { AccountMenu, readProfile } from "./account"
import { Profile } from "./profile"
import { Button, ErrorMessage } from "./ui"
import { Flower, WeddingStatus } from "./wedding-art"
import "./styles.css"

const inviteKey = "samjhauta.pending-invitation"
const themeKey = "samjhauta.theme"
const Dashboard = lazy(() => import("./workspace").then(module => ({ default: module.Dashboard })))
const JoinView = lazy(() => import("./workspace").then(module => ({ default: module.JoinView })))
const NegotiationView = lazy(() => import("./workspace").then(module => ({ default: module.NegotiationView })))
if (location.pathname === "/vote" && location.hash) {
  const link = new URLSearchParams(location.hash.slice(1)).get("poll")
  sessionStorage.removeItem(ballotKey)
  if (link && /^[a-f0-9-]{36}$/.test(link)) sessionStorage.setItem(ballotKey, link)
  history.replaceState(null, "", "/vote")
}
const cleanedInvite = new URLSearchParams(location.hash.slice(1)).get("token")
if (location.pathname === "/join" && location.hash) {
  if (cleanedInvite && /^[a-f0-9]{64}$/.test(cleanedInvite)) sessionStorage.setItem(inviteKey, cleanedInvite)
  else sessionStorage.removeItem(inviteKey)
  history.replaceState(null, "", "/join")
}

const initialTheme = localStorage.getItem(themeKey)
  ?? "light"
document.documentElement.dataset.theme = initialTheme

export default function App() {
  const [path, setPath] = useState(location.pathname)
  const [theme, setTheme] = useState(initialTheme)
  const [inviteToken, setInviteToken] = useState(sessionStorage.getItem(inviteKey))
  const [invitation, setInvitation] = useState<InvitePreview | null>(null)
  const [reset, setReset] = useState(Boolean(sessionStorage.getItem(resetKey)))
  const [session, setSession] = useState<Session | null | undefined>(undefined)
  const [authProblem, setAuthProblem] = useState("")
  const [signedIn, setSignedIn] = useState(false)
  const [joinedSide, setJoinedSide] = useState<Side | null>(null)

  const navigate = useCallback((next: string, replace = false) => {
    if (location.pathname !== next || location.search) {
      if (replace) history.replaceState(null, "", next)
      else history.pushState(null, "", next)
    }
    setPath(next)
    window.scrollTo(0, 0)
  }, [])

  const client = authClient
  useEffect(() => {
    setInvitation(null)
    if (!inviteToken) return
    const controller = new AbortController()
    void fetch(apiUrl("/invites/preview"), {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: inviteToken }), cache: "no-store", signal: controller.signal,
    }).then(async response => {
      if (response.ok) {
        const details: InvitePreview = await response.json()
        if (!controller.signal.aborted) setInvitation(details)
      }
    }).catch(() => { /* The invite can still be redeemed if preview is unavailable. */ })
    return () => controller.abort()
  }, [inviteToken])
  useEffect(() => {
    const onLink = () => {
      if (location.pathname === "/vote" && location.hash.startsWith("#poll=")) location.reload()
    }
    const pop = () => setPath(location.pathname)
    window.addEventListener("popstate", pop)
    window.addEventListener("hashchange", onLink)
    return () => {
      window.removeEventListener("popstate", pop)
      window.removeEventListener("hashchange", onLink)
    }
  }, [])
  useEffect(() => {
    if (!client) return
    const { data: { subscription } } = client.auth.onAuthStateChange((event, session) => {
      setSession(session)
      if (event === "INITIAL_SESSION" && location.pathname === "/auth/callback") {
        if (!session) setAuthProblem("Google sign in could not be completed. Try again or use email.")
        else setSignedIn(true)
        navigate(sessionStorage.getItem("samjhauta.vote-return") ? "/vote" : sessionStorage.getItem(inviteKey) ? "/join" : session ? "/app" : "/signin", true)
      }
      if (event === "INITIAL_SESSION") sessionStorage.removeItem("samjhauta.vote-return")
      if (event === "INITIAL_SESSION" && !session) {
        sessionStorage.removeItem(resetKey)
        setReset(false)
      }
    })
    return () => subscription.unsubscribe()
  }, [client, navigate])

  useEffect(() => {
    if (!signedIn) return
    const timer = window.setTimeout(() => setSignedIn(false), 3500)
    return () => window.clearTimeout(timer)
  }, [signedIn])

  useEffect(() => {
    if (!joinedSide) return
    const timer = window.setTimeout(() => setJoinedSide(null), 4500)
    return () => window.clearTimeout(timer)
  }, [joinedSide])

  function setRecovery(active: boolean) {
    if (active) sessionStorage.setItem(resetKey, "active")
    else sessionStorage.removeItem(resetKey)
    setReset(active)
  }

  function finishInvite(id?: string, side?: Side) {
    sessionStorage.removeItem(inviteKey)
    setInviteToken(null)
    setJoinedSide(side ?? null)
    navigate(id ? `/negotiations/${id}` : "/app", true)
  }

  async function signOut() {
    if (!client) return
    setSignedIn(false)
    setJoinedSide(null)
    setAuthProblem("")
    try {
      const { error } = await client.auth.signOut({ scope: "local" })
      if (error) throw error
      navigate(path === "/vote" ? "/vote" : inviteToken ? "/join" : "/signin", true)
    } catch {
      setAuthProblem("Couldn’t sign out. Try again.")
    }
  }

  const themeToggle = <Button type="button" variant="ghost" className="theme-toggle" aria-label={theme === "dark" ? "Use light theme" : "Use dark theme"}
            onClick={() => {
              const next = theme === "dark" ? "light" : "dark"
              localStorage.setItem(themeKey, next)
              document.documentElement.dataset.theme = next
              setTheme(next)
            }}>{theme === "dark" ? <Sun size={19} aria-hidden="true" /> : <Moon size={19} aria-hidden="true" />}{session && !reset && (theme === "dark" ? "Light theme" : "Dark theme")}</Button>
  const detail = /^\/negotiations\/([0-9a-f-]{36})(\/shared)?$/i.exec(path)
  const voting = path === "/vote"
  const join = path === "/join" || (Boolean(inviteToken) && ["/signin", "/signup", "/auth/callback"].includes(path))
  const profile = session ? readProfile(session) : null
  return <>
    <a className="skip-link" href="#main">Skip to content</a>
    <header className="site-header">
      <div className="site-inner">
        <Brand />
        {session && !reset && !voting && <nav className="workspace-nav" aria-label="Your workspace">
          {[["/app", "Plans"], ["/history", "History"]].map(([href, label]) => <a key={href} href={href} aria-current={path === href ? "page" : undefined}>{label}</a>)}
        </nav>}
        <div className="header-actions">
          {voting && session && !reset ? <Button variant="ghost" onClick={() => void signOut()}>Sign out</Button> : session && !reset
            ? <AccountMenu key={session.user.id} session={session} onSignOut={signOut}>{themeToggle}</AccountMenu>
            : themeToggle}
        </div>
      </div>
    </header>
    <main id="main" className="page">

      {!client ? <section className="card stack">
        <Flower className="workspace-motif" /><h1>Samjhauta is unavailable</h1><p className="muted">Please try signing in again shortly.</p>
      </section> : session === undefined ?
        <WeddingStatus label={voting ? "Loading vote" : "Loading your workspace"} /> :
        !session || reset ? <><AuthView client={client} invited={join} invitation={invitation} session={session} onReset={setRecovery} onSignedIn={() => setSignedIn(!voting)} callbackError={authProblem} startWithSignup={path === "/signup"} /></> :
          <div key={session.user.id}>
            <ErrorMessage error={authProblem} />
            {!voting && (signedIn || joinedSide) && <div className="auth-toast"><AuthSuccess>{joinedSide ? "You joined the negotiation." : "Signed in successfully."}</AuthSuccess></div>}
            <Suspense fallback={<WeddingStatus label={voting ? "Loading vote" : "Loading your workspace"} />}>
              {path === "/vote" ? <FamilyBallot /> : join ? <JoinView inviteToken={inviteToken} invitation={invitation} token={session.access_token} email={session.user.email} displayName={profile?.name ?? ""} onJoined={finishInvite} onDismiss={() => finishInvite()} /> :
              detail ? <NegotiationView key={detail[1]} id={detail[1]} sharedRoute={Boolean(detail[2])} token={session.access_token} userId={session.user.id} navigate={navigate} /> :
                path === "/profile" ? <Profile client={client} session={session} onSignOut={signOut} /> :
                ["/app", "/history", "/signin", "/signup", "/auth/callback"].includes(path) ? <Dashboard key={session.user.id} token={session.access_token} userId={session.user.id} navigate={navigate} historyOnly={path === "/history"} profileName={profile?.name} preferredSide={profile?.side} /> :
                  <section className="card stack"><h1>Page unavailable</h1><Button asChild><a href="/app">Your negotiations</a></Button></section>}
            </Suspense>
          </div>}
    </main>
  </>
}
