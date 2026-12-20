import { useEffect, useState } from "react"

export function notifySaved(message: string) {
  window.dispatchEvent(new CustomEvent("samjhauta:saved", { detail: message }))
}

export function SaveNotice() {
  const [notice, setNotice] = useState<{ message: string; key: number }>()
  useEffect(() => {
    let timer: number
    let key = 0
    function show(event: Event) {
      window.clearTimeout(timer)
      setNotice({ message: (event as CustomEvent<string>).detail, key: ++key })
      timer = window.setTimeout(() => setNotice(undefined), 2500)
    }
    window.addEventListener("samjhauta:saved", show)
    return () => {
      window.removeEventListener("samjhauta:saved", show)
      window.clearTimeout(timer)
    }
  }, [])
  return notice && <div key={notice.key} role="status" className="save-notice">
    <svg width="52" height="52" viewBox="0 0 52 52" aria-hidden="true">
      <circle cx="26" cy="26" r="26" fill="#15734c" />
      <path d="M14 26l8 8 16-17" fill="none" stroke="white" strokeWidth="4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
    {notice.message}
  </div>
}
