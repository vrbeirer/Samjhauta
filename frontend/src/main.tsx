import { preferences, themeKey } from "./browser-state"
import { Globe, Mail } from "lucide-react"
import { SaveNotice } from "./save-notice"
import { lazy, StrictMode, Suspense } from "react"
import { createRoot } from "react-dom/client"
import "@fontsource-variable/playfair/wght.css"
import "@fontsource/poppins/latin-400.css"
import "@fontsource/poppins/latin-500.css"
import "@fontsource/poppins/latin-600.css"
import "./mandap.css"
import { LoadingLogo } from "./wedding-art"

document.documentElement.dataset.theme = preferences.getItem(themeKey) === "dark" ? "dark" : "light"

const Screen = location.pathname === "/"
  ? lazy(() => import("./home"))
  : lazy(() => import("./app"))

createRoot(document.getElementById("root")!).render(
  <StrictMode><Suspense fallback={<div className="initial-loading" role="status" aria-label="Loading"><LoadingLogo /></div>}><Screen /><SaveNotice /><footer className="site-credit">
    <span>designed and developed by pranav © 2027</span>
    <nav aria-label="Developer links">
      <a href="https://www.linkedin.com/in/patil04/" target="_blank" rel="noopener noreferrer" aria-label="LinkedIn" title="LinkedIn">
        <svg viewBox="0 0 24 24" width="19" height="19" fill="currentColor" aria-hidden="true">
          <path fillRule="evenodd" d="M4 2h16a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2Zm1.2 7.5v9.4h3V9.5Zm1.5-4.7a1.75 1.75 0 1 0 0 3.5 1.75 1.75 0 1 0 0-3.5ZM10 9.5v9.4h3v-5.1c0-2.7 3.5-2.9 3.5 0v5.1h3v-5.8c0-4.4-4.6-4.9-6.5-2.5V9.5Z" />
        </svg>
      </a>
      <a href="mailto:pranavp4.work@gmail.com" aria-label="Email Pranav" title="Email Pranav"><Mail size={20} aria-hidden="true" /></a>
      <a href="https://pranav4.me/" target="_blank" rel="noopener noreferrer" aria-label="Portfolio" title="Portfolio"><Globe size={20} aria-hidden="true" /></a>
    </nav>
  </footer></Suspense></StrictMode>,
)
