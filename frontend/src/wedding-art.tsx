import type { Side } from "./api"
import "./wedding-art.css"

export const portraits = {
  dulha: "Dulha · Groom",
  dulhan: "Dulhan · Bride",
  "bride-mother": "Mother of the bride",
  "groom-father": "Father of the groom",
  dadi: "Family elder Dadi",
  sibling: "Sibling planner",
} as const
export type Portrait = keyof typeof portraits
export const familyPortrait: Record<Side, Portrait> = { dulhan: "dulhan", dulha: "dulha" }

export function Flower({ className }: { className?: string }) {
  return <svg className={className} viewBox="0 0 48 48" fill="none" aria-hidden="true">
    {[0, 60, 120, 180, 240, 300].map(angle => <ellipse key={angle} cx="24" cy="13" rx="7" ry="10" transform={`rotate(${angle} 24 24)`} fill="currentColor" />)}
    <circle cx="24" cy="24" r="6" fill="#f9d88f" />
  </svg>
}

export function WeddingAvatar({ portrait, size = 100, alt = "" }: {
  portrait: Portrait
  size?: number
  alt?: string
}) {
  const src = portrait === "dulha" || portrait === "dulhan"
    ? `/${portrait}-portrait.svg`
    : `/mandap-art/${portrait}.jpg`
  return <img className="wedding-avatar" src={src}
    width={size} height={size} alt={alt} decoding="async" />
}

export function WeddingScene({ className = "", priority = false }: { className?: string; priority?: boolean }) {
  return <div className={`wedding-scene ${className}`}>
    <img src="/mandap-art/couple.png" width={896} height={1200}
      alt="Illustrated bride and groom in Indian wedding attire" fetchPriority={priority ? "high" : "auto"} />
  </div>
}

export function MandapCrown() {
  return <svg className="mandap-crown" viewBox="0 0 1120 96" fill="none" preserveAspectRatio="none" aria-hidden="true">
    <path d="M0 94C160 88 340 44 560 10C780 44 960 88 1120 94" />
    <path d="M0 86C160 80 340 38 560 4C780 38 960 80 1120 86" strokeDasharray="4 5" />
    <circle cx="560" cy="10" r="6" />
    <circle cx="420" cy="34" r="4.5" />
    <circle cx="700" cy="34" r="4.5" />
    <circle cx="280" cy="62" r="4.5" />
    <circle cx="840" cy="62" r="4.5" />
    <circle cx="140" cy="84" r="4" />
    <circle cx="980" cy="84" r="4" />
  </svg>
}

export function LoadingLogo() {
  return <span className="loading-logo" aria-hidden="true" />
}

export function WeddingStatus({ label }: { label: string }) {
  return <div className="wedding-status" role="status">
    <div className="workspace-loading-label"><LoadingLogo /><span>{label}…</span></div>
  </div>
}
