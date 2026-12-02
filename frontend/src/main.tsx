import { lazy, StrictMode, Suspense } from "react"
import { createRoot } from "react-dom/client"
import "@fontsource-variable/geist"
import "@fontsource-variable/fraunces"

const Screen = location.pathname === "/"
  ? lazy(() => import("./home"))
  : lazy(() => import("./app"))

createRoot(document.getElementById("root")!).render(
  <StrictMode><Suspense fallback={null}><Screen /></Suspense></StrictMode>,
)
