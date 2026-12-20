import { usePhoto } from "./photo"
import { ChevronDown, LogOut, Settings, UserRound, LayoutDashboard } from "lucide-react"
import { useEffect, useRef, useState, type ReactNode } from "react"
import type { Session } from "@supabase/supabase-js"
import type { Side } from "./api"
import { LoadingLogo, portraits, WeddingAvatar, type Portrait } from "./wedding-art"
import "./account.css"

export function readProfile(session: Session) {
  const data = session.user.user_metadata
  return {
    name: typeof data.full_name === "string" ? data.full_name.slice(0, 80) : "",
    side: (data.samjhauta_side === "dulha" || data.samjhauta_side === "dulhan" ? data.samjhauta_side : "") as Side | "",
    portrait: (Object.hasOwn(portraits, data.samjhauta_portrait ?? "") ? data.samjhauta_portrait : "") as Portrait | "",
  }
}

export function AccountMenu({ session, onSignOut, children }: {
  session: Session
  onSignOut: () => Promise<void>
  children?: ReactNode
}) {
  const { name, portrait, side } = readProfile(session)
  const photo = usePhoto(session.user.id)
  const avatar = portrait || side
  const label = name.trim() || session.user.email?.split("@")[0] || "My account"
  const initials = label.split(/\s+/).slice(0, 2).map(word => Array.from(word)[0]).join("").toUpperCase()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(false)
  const root = useRef<HTMLDivElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    if (!open) return
    function dismiss(event: Event) {
      if (!root.current?.contains(event.target as Node)) setOpen(false)
    }
    document.addEventListener("pointerdown", dismiss)
    document.addEventListener("focusin", dismiss)
    return () => {
      document.removeEventListener("pointerdown", dismiss)
      document.removeEventListener("focusin", dismiss)
    }
  }, [open])
  return <div className="account" ref={root} onKeyDown={event => {
    if (event.key === "Escape" && open) {
      setOpen(false)
      trigger.current?.focus()
    }
  }}>
    <button type="button" ref={trigger} aria-expanded={open} aria-controls="account-options" aria-label={"Account for " + label}
      onClick={() => setOpen(!open)} className="account-trigger">
      {photo ? <img className="wedding-avatar" src={photo} width={38} height={38} alt="" /> : avatar ? <WeddingAvatar portrait={avatar} size={38} /> : <span className="account-initials">{initials}</span>}
      <span className="account-first">{label.split(" ")[0]}</span><ChevronDown size={16} />
    </button>
    <div id="account-options" className="account-options" hidden={!open}>
      <div className="account-id"><strong>{label}</strong><span>{session.user.email}</span></div>
      <a href="/app"><LayoutDashboard size={17} />My plans</a>
      <a href="/profile"><UserRound size={17} />Your profile</a>
      <a href="/profile#settings" onClick={() => setOpen(false)}><Settings size={17} />Account settings</a>
      {children}
      <button type="button" disabled={busy} onClick={async () => {
        setBusy(true)
        setError(false)
        try { await onSignOut() } catch { setError(true) } finally { setBusy(false) }
      }}>{busy ? <LoadingLogo /> : <LogOut size={17} />}{busy ? "Signing out…" : "Sign out"}</button>
      {error && <p role="alert">Couldn’t sign out. Please try again.</p>}
    </div>
  </div>
}
