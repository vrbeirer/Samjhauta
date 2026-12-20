import { createPortal } from "react-dom"
import type { CSSProperties } from "react"
import { notifySaved } from "./save-notice"
import { Share2, ThumbsDown, ThumbsUp } from "lucide-react"
import { useState } from "react"
import { api, message } from "./api"
import { Button, ErrorMessage } from "./ui"

export function ResultActions({ id, token, navigate }: {
  id: string
  token: string
  navigate: (path: string) => void
}) {
  const [comment, setComment] = useState("")
  const [feedbackDone, setFeedbackDone] = useState(false)
  const [saving, setSaving] = useState(false)
  const [notice, setNotice] = useState("")
  const [error, setError] = useState("")

  async function sendFeedback(helpful: boolean) {
    setSaving(true)
    setError("")
    try {
      await api(token, "/negotiations/" + id + "/feedback", {
        method: "POST", body: JSON.stringify({ helpful, comment: comment.trim() || null }),
      })
      setFeedbackDone(true)
      notifySaved("Feedback saved.")
    } catch (error) {
      setError(message(error))
    } finally {
      setSaving(false)
    }
  }

  async function share() {
    setError("")
    const url = new URL("/", window.location.origin).href
    try {
      if (navigator.share) {
        await navigator.share({ title: "Samjhauta", text: "Plan a wedding together", url })
      } else {
        await navigator.clipboard.writeText(url)
        setNotice("Public Samjhauta link copied.")
      }
    } catch (error) {
      if (!(error instanceof DOMException && error.name === "AbortError")) {
        setError("Couldn’t share the public link. You can copy it from the homepage.")
      }
    }
  }

  return <div className="result-tools stack">
    <details className="round-costs">
      <summary>Feedback and sharing</summary>
      <div className="stack">
      {feedbackDone ? <p role="status">Thanks for your feedback.</p> : <div className="stack">
        <label>One line of feedback <span className="muted">(optional)</span>
          <input className="control" value={comment} onChange={event => setComment(event.target.value)} maxLength={240} disabled={saving} />
        </label>
        <fieldset className="feedback-choice" disabled={saving} aria-busy={saving}>
          <legend>Was this result helpful?</legend>
          <Button type="button" variant="outline" onClick={() => void sendFeedback(true)}><ThumbsUp size={16} aria-hidden="true" /> Yes</Button>
          <Button type="button" variant="outline" onClick={() => void sendFeedback(false)}><ThumbsDown size={16} aria-hidden="true" /> No</Button>
        </fieldset>
      </div>}
      <div className="result-actions">
        <Button type="button" variant="ghost" onClick={() => navigate("/app")}>Start another negotiation</Button>
        <Button type="button" variant="ghost" onClick={() => void share()}><Share2 size={16} aria-hidden="true" /> Share Samjhauta</Button>
      </div>
      {notice && <p role="status">{notice}</p>}
    </div>
    </details>
    <ErrorMessage error={error} />
  </div>
}

export function PlanCelebration({ round }: { round: number }) {
  return createPortal(<div className="plan-celebration" aria-hidden="true">
    <div className="agreement-seal">
      <div className="linked-rings"><span /><span /></div>
      <strong>Both families agreed</strong>
      <span>Round {round} · Wedding plan confirmed</span>
    </div>
    {Array.from({ length: 72 }, (_, index) => <i key={index} style={{
      left: (index * 37 % 100) + "%",
      animationDelay: (index * 47 % 930) + "ms",
      "--drift": (index * 53 % 210 - 105) + "px",
    } as CSSProperties} />)}
  </div>, document.body)
}
