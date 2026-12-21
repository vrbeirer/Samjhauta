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

export function WeddingScene() {
  return <div className="wedding-scene">
    <img src="/mandap-art/couple.png" width={896} height={1200}
      alt="Illustrated bride and groom in Indian wedding attire" />
  </div>
}

export function LoadingLogo() {
  return <span className="loading-logo" aria-hidden="true" />
}

export function WeddingStatus({ label }: { label: string }) {
  return <div className="wedding-status" role="status">
    <LoadingLogo /><span>{label}…</span>
  </div>
}
