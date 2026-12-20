import { SaveNotice } from "./save-notice"
import { useEffect, useState, lazy, StrictMode, Suspense } from "react"
import { createRoot } from "react-dom/client"
import "@fontsource-variable/playfair/wght.css"
import "@fontsource/poppins/latin-400.css"
import "@fontsource/poppins/latin-500.css"
import "@fontsource/poppins/latin-600.css"
import "./mandap.css"
import { WeddingStatus } from "./wedding-art"

document.documentElement.dataset.theme = localStorage.getItem("samjhauta.theme") === "dark" ? "dark" : "light"

function ScreenLoader() {
  const [visit, setVisit] = useState(1)
  useEffect(() => {
    let timer: number
    let previous = location.pathname
    let sequence = 1
    function start(event: Event) {
      if (event.type !== "samjhauta:screen" && location.pathname === previous) return
      previous = location.pathname
      setVisit(++sequence)
      schedule()
    }
    function schedule() {
      window.clearTimeout(timer)
      timer = window.setTimeout(() => setVisit(0), 3200)
    }
    schedule()
    window.addEventListener("samjhauta:screen", start)
    window.addEventListener("popstate", start)
    window.addEventListener("samjhauta:navigate", start)
    return () => {
      window.clearTimeout(timer)
      window.removeEventListener("samjhauta:screen", start)
      window.removeEventListener("popstate", start)
      window.removeEventListener("samjhauta:navigate", start)
    }
  }, [])
  return visit ? <div key={visit} className="screen-loader" aria-live="polite">
    <span className="logo-bloom" aria-hidden="true" />Samjhauta.
  </div> : null
}

const Screen = location.pathname === "/"
  ? lazy(() => import("./home"))
  : lazy(() => import("./app"))

createRoot(document.getElementById("root")!).render(
  <StrictMode><ScreenLoader /><Suspense fallback={<div className="initial-loading"><WeddingStatus label="Opening Samjhauta" /></div>}><Screen /><SaveNotice /><footer className="site-credit">designed and developed by pranav © 2027</footer></Suspense></StrictMode>,
)
