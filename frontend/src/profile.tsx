import type { Session, SupabaseClient } from "@supabase/supabase-js"
import { useState, type FormEvent } from "react"
import { sideName, type Side } from "./api"
import { AuthSuccess } from "./auth"
import { Button, ErrorMessage, Input } from "./ui"
import { WeddingAvatar, outfitColors, skinTones, type OutfitColor, type SkinTone } from "./wedding-art"

export function readProfile(session: Session) {
  const data = session.user.user_metadata
  return {
    name: typeof data.full_name === "string" ? data.full_name.slice(0, 80) : "",
    side: (data.samjhauta_side === "dulha" || data.samjhauta_side === "dulhan" ? data.samjhauta_side : "") as Side | "",
    tone: (Object.hasOwn(skinTones, data.samjhauta_tone ?? "") ? data.samjhauta_tone : "warm") as SkinTone,
    outfit: (Object.hasOwn(outfitColors, data.samjhauta_outfit ?? "") ? data.samjhauta_outfit : "maroon") as OutfitColor,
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
            samjhauta_tone: profile.tone, samjhauta_outfit: profile.outfit,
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
        <div className="profile-preview"><WeddingAvatar side={profile.side || "dulhan"} tone={profile.tone} outfit={profile.outfit} /><div><h2>{profile.name || "Your avatar"}</h2><p className="muted">{session.user.email}</p></div></div>
        <label>Display name<Input value={profile.name} maxLength={80} autoComplete="name" required onChange={event => setProfile({ ...profile, name: event.target.value })} /></label>
        <label>Preferred side<select className="control" value={profile.side} onChange={event => setProfile({ ...profile, side: event.target.value as Side | "" })}>
          <option value="">Choose each time</option><option value="dulhan">{sideName.dulhan}</option><option value="dulha">{sideName.dulha}</option>
        </select></label>
        <div className="avatar-options">
          <label>Skin tone<select className="control" value={profile.tone} onChange={event => setProfile({ ...profile, tone: event.target.value as SkinTone })}>
            <option value="warm">Warm</option><option value="light">Light</option><option value="deep">Deep</option>
          </select></label>
          <label>Outfit<select className="control" value={profile.outfit} onChange={event => setProfile({ ...profile, outfit: event.target.value as OutfitColor })}>
            <option value="maroon">Maroon</option><option value="rose">Rose</option><option value="ivory">Ivory</option><option value="emerald">Emerald</option>
          </select></label>
        </div>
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
