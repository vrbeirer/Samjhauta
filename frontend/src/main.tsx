import { SaveNotice } from "./save-notice"
import { lazy, StrictMode, Suspense } from "react"
import { createRoot } from "react-dom/client"
import "@fontsource-variable/playfair/wght.css"
import "@fontsource/poppins/latin-400.css"
import "@fontsource/poppins/latin-500.css"
import "@fontsource/poppins/latin-600.css"
import "./mandap.css"
import { LoadingLogo } from "./wedding-art"

document.documentElement.dataset.theme = localStorage.getItem("samjhauta.theme") === "dark" ? "dark" : "light"

const Screen = location.pathname === "/"
  ? lazy(() => import("./home"))
  : lazy(() => import("./app"))

createRoot(document.getElementById("root")!).render(
  <StrictMode><Suspense fallback={<div className="initial-loading" role="status" aria-label="Loading"><LoadingLogo /></div>}><Screen /><SaveNotice /><footer className="site-credit">
    <span>designed and developed by pranav © 2027</span>
    <nav aria-label="Developer links">
      <a href="https://www.linkedin.com/in/patil04/" target="_blank" rel="noopener noreferrer">LinkedIn</a>
      <a href="mailto:pranavp4.work@gmail.com">pranavp4.work@gmail.com</a>
      <a href="https://pranav4.me" target="_blank" rel="noopener noreferrer">Portfolio ↗</a>
    </nav>
  </footer></Suspense></StrictMode>,
)
