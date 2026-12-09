import type { Session, SupabaseClient } from "@supabase/supabase-js"
import { useState, type FormEvent } from "react"
import { sideName, type Side } from "./api"
import { AuthSuccess } from "./auth"
import { Button, ErrorMessage, Input } from "./ui"
import { familyPortrait, portraits, WeddingAvatar, type Portrait } from "./wedding-art"

export function readProfile(session: Session) {
  const data = session.user.user_metadata
  return {
    name: typeof data.full_name === "string" ? data.full_name.slice(0, 80) : "",
    side: (data.samjhauta_side === "dulha" || data.samjhauta_side === "dulhan" ? data.samjhauta_side : "") as Side | "",
    portrait: (Object.hasOwn(portraits, data.samjhauta_portrait ?? "") ? data.samjhauta_portrait : "") as Portrait | "",
  }
}

export function Profile({ client, session, onSignOut }: { client: SupabaseClient; session: Session; onSignOut: () => Promise<void> }) {
  const [profile, setProfile] = useState(() => readProfile(session))
  const [busy, setBusy] = useState(false)
  const [notice, setNotice] = useState("")
  const [error, setError] = useState("")

  async function save(event: FormEvent<HTMLFormElement>, changingPassword = false) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    setBusy(true)
    setNotice("")
    setError("")
    try {
      const result = changingPassword
        ? await client.auth.updateUser({ password: String(fields.get("password") ?? "") })
        : await client.auth.updateUser({ data: {
            full_name: profile.name.trim(), samjhauta_side: profile.side,
            samjhauta_portrait: profile.portrait,
          } })
      if (result.error) throw result.error
      if (changingPassword) form.reset()
      setNotice(changingPassword ? "Password updated." : "Profile saved.")
    } catch {
      setError(changingPassword ? "Couldn’t update your password. Sign in again, then try a new password." : "Couldn’t save your profile. Try again shortly.")
    } finally {
      setBusy(false)
    }
  }

  return <>
    <div className="page-heading"><h1>Your profile</h1><p className="muted">Manage your name, wedding avatar, and account.</p></div>
    <div className="workspace-grid">
      <form className="card stack" onSubmit={save}>
        <div className="profile-preview"><WeddingAvatar portrait={profile.portrait || familyPortrait[profile.side || "dulhan"]} /><div><h2>{profile.name || "Your avatar"}</h2><p className="muted">{session.user.email}</p></div></div>
        <label>Display name<Input value={profile.name} maxLength={80} autoComplete="name" required onChange={event => setProfile({ ...profile, name: event.target.value })} /></label>
        <label>Preferred side<select className="control" value={profile.side} onChange={event => setProfile({ ...profile, side: event.target.value as Side | "" })}>
          <option value="">Choose each time</option><option value="dulhan">{sideName.dulhan}</option><option value="dulha">{sideName.dulha}</option>
        </select></label>
        <label>Avatar<select className="control" value={profile.portrait} onChange={event => setProfile({ ...profile, portrait: event.target.value as Portrait | "" })}>
          <option value="">Match my side</option>
          {Object.entries(portraits).map(([portrait, label]) => <option key={portrait} value={portrait}>{label}</option>)}
        </select></label>
        <Button type="submit" disabled={busy}>Save profile</Button>
      </form>
      <section className="card stack">
        <h2>Account settings</h2>
        <form className="stack" onSubmit={event => void save(event, true)}>
          <label>New password<Input type="password" name="password" autoComplete="new-password" minLength={8} required /></label>
          <Button type="submit" variant="outline" disabled={busy}>Change password</Button>
        </form>
        <Button type="button" variant="ghost" onClick={() => void onSignOut()} disabled={busy}>Sign out of this device</Button>
        <ErrorMessage error={error} />{notice && <AuthSuccess>{notice}</AuthSuccess>}
      </section>
    </div>
  </>
}
