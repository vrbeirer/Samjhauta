import { Download, Share2, ThumbsDown, ThumbsUp } from "lucide-react"
import { useState } from "react"
import { api, apiResponse, pdfFilename, message } from "./api"
import { Button, ErrorMessage } from "./ui"

export function ResultActions({ id, token, fit, navigate }: {
  id: string
  token: string
  fit: boolean
  navigate: (path: string) => void
}) {
  const [comment, setComment] = useState("")
  const [feedbackDone, setFeedbackDone] = useState(false)
  const [saving, setSaving] = useState(false)
  const [downloading, setDownloading] = useState(false)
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
    } catch (error) {
      setError(message(error))
    } finally {
      setSaving(false)
    }
  }

  async function download() {
    setDownloading(true)
    setError("")
    try {
      const response = await apiResponse(token, "/negotiations/" + id + "/export?view=summary", {
        method: "POST",
        headers: { Accept: "application/pdf" },
        body: JSON.stringify({ negotiation_id: id, action: "export", confirmed: true }),
      })
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement("a")
      link.href = url
      link.download = pdfFilename(response)
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
    } catch (error) {
      setError(message(error))
    } finally {
      setDownloading(false)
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
    {fit && <div className="result-actions">
      <Button type="button" onClick={() => void download()} disabled={downloading}>
        <Download size={16} aria-hidden="true" /> {downloading ? "Preparing PDF…" : "Download plan summary"}
      </Button>
      <p className="caption">Includes both names, the rounds and the final estimate. Your private notes are excluded.</p>
    </div>}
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

export function PlanCelebration() {
  return <div className="plan-celebration" aria-hidden="true">
    {Array.from({ length: 12 }, (_, index) => <i key={index} />)}
  </div>
}
