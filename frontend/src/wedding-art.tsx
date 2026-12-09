import type { Side } from "./api"
import "./wedding-art.css"

export const skinTones = { warm: "#c48058", light: "#e6a477", deep: "#8e513d" } as const
export const outfitColors = { maroon: "#793647", rose: "#a74b61", ivory: "#f0d19c", emerald: "#275e4c" } as const
export type SkinTone = keyof typeof skinTones
export type OutfitColor = keyof typeof outfitColors

export function Flower({ className }: { className?: string }) {
  return <svg className={className} viewBox="0 0 48 48" fill="none" aria-hidden="true">
    {[0, 60, 120, 180, 240, 300].map(angle => <ellipse key={angle} cx="24" cy="13" rx="7" ry="10" transform={`rotate(${angle} 24 24)`} fill="currentColor" />)}
    <circle cx="24" cy="24" r="6" fill="#f9d88f" />
  </svg>
}

export function Diya() {
  return <svg className="art-diya" viewBox="0 0 64 45" fill="none" aria-hidden="true">
    <path d="M32 3c4 9 10 13 6 21-2 5-11 5-13 0-3-6 2-13 7-21Z" fill="#dc8b48" /><path d="M6 28h52L48 40H16Z" fill="currentColor" /><path d="M12 32h40" stroke="#f3c783" strokeWidth="2" />
  </svg>
}

export function WeddingAvatar({ side, tone = "warm", outfit, size = 100, medallion = true }: { side: Side; tone?: SkinTone; outfit?: OutfitColor; size?: number; medallion?: boolean }) {
  const skin = skinTones[tone]
  const fabric = outfitColors[outfit ?? (side === "dulhan" ? "maroon" : "ivory")]
  const bride = side === "dulhan"
  return <svg className={`wedding-avatar avatar-${side}`} width={size} height={size} viewBox="0 0 160 160" aria-hidden="true">
    {medallion && <>
      <circle cx="80" cy="80" r="77" fill={bride ? "#e3ece4" : "#f6e7be"} />
      <circle cx="80" cy="80" r="69" fill="none" stroke="#b3833c" strokeDasharray="2 5" strokeWidth="1.8" />
    </>}
    {bride ? <>
      <path d="M25 133Q27 29 55 18q25-15 52 1 28 14 30 114Z" fill={fabric} />
      <path d="M29 131Q36 31 60 21q24-12 46 4 22 17 27 107" fill="none" stroke="#e5ae58" strokeWidth="4" />
      <path d="M49 93q-6-18-1-32 7-17 33-17 20 0 30 19l4 35Z" fill="#362429" />
      <path d="M46 145q2-34 24-36h21q22 5 27 36" fill={fabric} stroke="#e5ae58" strokeWidth="3" />
      <path d="M54 126l40 16m23-17-18 13" stroke="#efb663" strokeWidth="4" />
    </> : <>
      <path d="M30 138q9-28 39-33h21q31 4 42 33l-16 10H45Z" fill={fabric} />
      <path d="M76 114v32m7-34v34" stroke="#9a5e42" strokeWidth="2" />
      <path d="m55 117 47 27" stroke="#873b4e" strokeWidth="8" />
      <path d="M46 62q-1-19 14-31 30-19 53 10l5 26Z" fill="#362429" />
    </>}
    <path d="M70 100h20v14q-10 10-20 0Z" fill={skin} />
    <path d="M53 61q7 3 12-10 25 15 43 7l-1 25q-5 19-26 24-20-3-26-22Z" fill={skin} />
    <path d="M66 75h3m22 0h3" stroke="#39242a" strokeWidth="3" strokeLinecap="round" />
    <path d="M74 91q6 6 13-1" fill="none" stroke="#633331" strokeWidth="2" strokeLinecap="round" />
    {bride ? <>
      <path d="M79 45v14" stroke="#eeb96e" strokeWidth="2" /><circle cx="79" cy="61" r="3.1" fill="#eeb96e" />
      <path d="M52 87v10m55-10v10M62 117q17 14 35 0" stroke="#f0c77f" strokeWidth="3" strokeLinecap="round" />
      <circle cx="55" cy="100" r="3" fill="#f0c77f" /><circle cx="108" cy="100" r="3" fill="#f0c77f" />
    </> : <>
      <path d="M42 57q6-34 44-34 34 1 33 34-22-8-36-5-19 7-41 5Z" fill="#8b4555" />
      <path d="M48 47q27-17 65-4m-64 10q40-2 62-15" fill="none" stroke="#f3c87b" strokeWidth="3" />
      <path d="M86 32q2-13 12-16-2 10-9 19Z" fill="#f3c87b" /><circle cx="86" cy="35" r="4" fill="#ffe9ac" />
      <path d="M74 86q5-4 7 0 4-4 8 0" stroke="#39242a" fill="none" strokeWidth="2" strokeLinecap="round" />
    </>}
  </svg>
}

export function WeddingScene({ className = "" }: { className?: string }) {
  return <div className={`wedding-scene ${className}`} role="img" aria-label="Illustrated bride in a lehenga and groom in a sherwani under a flowered mandap">
    <div className="art-arch" /><div className="art-arch art-arch-inner" />
    <div className="art-flowers"><Flower /><Flower /><Flower /><Flower /><Flower /></div>
    <div className="art-couple"><WeddingAvatar side="dulhan" outfit="emerald" size={180} medallion={false} /><WeddingAvatar side="dulha" tone="deep" size={180} medallion={false} /></div>
    <Diya />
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

export function WeddingStatus({ label }: { label: string }) {
  return <div className="wedding-status" role="status"><Flower /><span>{label}</span></div>
}
