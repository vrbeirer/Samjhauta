import { lazy, StrictMode, Suspense } from "react"
import { createRoot } from "react-dom/client"
import "@fontsource-variable/playfair/wght.css"
import "@fontsource/poppins/latin-400.css"
import "@fontsource/poppins/latin-500.css"
import "@fontsource/poppins/latin-600.css"
import "./mandap.css"
import { WeddingStatus } from "./wedding-art"

const Screen = location.pathname === "/"
  ? lazy(() => import("./home"))
  : lazy(() => import("./app"))

createRoot(document.getElementById("root")!).render(
  <StrictMode><Suspense fallback={<div className="initial-loading"><WeddingStatus label="Opening Samjhauta" /></div>}><Screen /></Suspense></StrictMode>,
)
