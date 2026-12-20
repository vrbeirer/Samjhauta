import type { Session, SupabaseClient } from "@supabase/supabase-js"
import { useEffect, useState, type FormEvent } from "react"
import { sideName, type Side } from "./api"
import { notifySaved } from "./save-notice"
import { cropPhoto, photoKey, usePhoto } from "./photo"
import { Button, ErrorMessage, Input } from "./ui"
import { familyPortrait, portraits, WeddingAvatar, type Portrait } from "./wedding-art"

import { readProfile } from "./account"

export function Profile({ client, session, onSignOut }: { client: SupabaseClient; session: Session; onSignOut: () => Promise<void> }) {
  useEffect(() => {
    if (location.hash === "#settings") document.getElementById("settings")?.focus()
  }, [])
  const [profile, setProfile] = useState(() => readProfile(session))
  const [busy, setBusy] = useState(false)
  const storedPhoto = usePhoto(session.user.id)
  const [draft, setDraft] = useState<string>()
  const photo = draft ?? storedPhoto
  const [photoError, setPhotoError] = useState("")

  async function choosePhoto(file: File) {
    setBusy(true)
    setPhotoError("")
    try { setDraft(await cropPhoto(file)) }
    catch { setPhotoError("Choose a valid JPG, PNG or WebP up to 5 MB.") }
    finally { setBusy(false) }
  }

  const [error, setError] = useState("")

  async function save(event: FormEvent<HTMLFormElement>, changingPassword = false) {
    event.preventDefault()
    const form = event.currentTarget
    const fields = new FormData(form)
    setBusy(true)
    setPhotoError("")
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
      if (!changingPassword && draft !== undefined) {
        try {
          const key = photoKey(session.user.id)
          if (draft) localStorage.setItem(key, draft)
          else localStorage.removeItem(key)
          window.dispatchEvent(new Event("profile-photo"))
          setDraft(undefined)
        } catch {
          setPhotoError("Profile saved, but this browser couldn’t store your photo change.")
          return
        }
      }
      notifySaved(changingPassword ? "Password updated." : "Profile saved.")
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
        <div className="profile-preview">{photo ? <img className="wedding-avatar" src={photo} width={100} height={100} alt="" /> : <WeddingAvatar portrait={profile.portrait || familyPortrait[profile.side || "dulhan"]} />}<div><h2>{profile.name || "Your avatar"}</h2><p className="muted">{session.user.email}</p></div></div>
        <label>Display name<Input value={profile.name} maxLength={80} autoComplete="name" required onChange={event => setProfile({ ...profile, name: event.target.value })} /></label>
        <label>Preferred side<select className="control" value={profile.side} onChange={event => setProfile({ ...profile, side: event.target.value as Side | "" })}>
          <option value="">Choose each time</option><option value="dulhan">{sideName.dulhan}</option><option value="dulha">{sideName.dulha}</option>
        </select></label>
        <label>Avatar<select className="control" value={profile.portrait} disabled={busy} onChange={event => { setDraft(""); setProfile({ ...profile, portrait: event.target.value as Portrait | "" }) }}>
          <option value="">Match my side</option>
          {Object.entries(portraits).map(([portrait, label]) => <option key={portrait} value={portrait}>{label}</option>)}
        </select></label>
        <label>Upload photo<input className="control" type="file" accept="image/jpeg,image/png,image/webp" disabled={busy}
          onChange={event => {
            const file = event.target.files?.[0]
            event.target.value = ""
            if (file) void choosePhoto(file)
          }} /></label>
        <p className="caption">JPG, PNG or WebP up to 5 MB. Your photo appears on your profile and account menu in this browser only.</p>
        {photo && <Button variant="outline" type="button" disabled={busy} onClick={() => setDraft("")}>Remove photo</Button>}
        <ErrorMessage error={photoError} />
        <Button type="submit" disabled={busy}>Save profile</Button>
      </form>
      <section id="settings" className="card stack" tabIndex={-1}>
        <h2>Account settings</h2>
        <form className="stack" onSubmit={event => void save(event, true)}>
          <label>New password<Input type="password" name="password" autoComplete="new-password" minLength={8} required /></label>
          <Button type="submit" variant="outline" disabled={busy}>Change password</Button>
        </form>
        <Button type="button" variant="ghost" onClick={() => void onSignOut()} disabled={busy}>Sign out of this device</Button>
        <ErrorMessage error={error} />
      </section>
    </div>
  </>
}
