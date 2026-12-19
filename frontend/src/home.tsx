import { ArrowDown, ArrowRight, LockKeyhole, Plus } from "lucide-react"
import { useEffect, useState } from "react"
import type { Session } from "@supabase/supabase-js"
import { Brand } from "./brand"
import { familyPortrait, Flower, portraits, WeddingAvatar, WeddingScene, type Portrait } from "./wedding-art"
import "./home.css"

const steps = [
  { title: "Open a wedding plan", text: "Enter a starting city and your side, then send the other family a private invitation." },
  { title: "Set your own priorities", text: "Each family enters its maximum contribution, guest range, preferred venue, and the functions it wants to include." },
  { title: "Decide together", text: "Compare proposals and review the full estimated budget. Both families confirm the same proposal to settle the plan." },
]

const questions = [
  ["Who can see our budget?", "Before both submissions are saved, only your side can view its budget and other details. Once both sides have submitted, both families can see them and editing closes."],
  ["How does the other family join?", "Send them the private invitation link from your workspace. They’ll need to sign in or verify their email before they can use it."],
  ["What can we plan here?", "Each family can choose its preferred city and venue, plus the guest range, contribution and functions it needs."],
  ["Can I edit my answers?", "Yes. You can update your answers until the second submission is saved."],
  ["How are wedding costs checked?", "Every proposal shows venue, taxes, catering, décor, photography, and transport. Published quotes, family entries, and planning estimates are labeled."],
  ["What if the two sides can’t agree?", "Either family can ask the mediator for another proposal. Samjhauta saves the differences after four rounds if you haven't agreed."],
]

function Example() {
  const [second, setSecond] = useState(false)
  return <section className="example" aria-label="Example wedding negotiation">
    <div className="sample-head"><span>Sample plan</span><span>Round {second ? 2 : 1} / 4</span></div>
    <h2>Pranav &amp; Siddhi</h2>
    <div key={String(second)} aria-live="polite" className="sample-body">
      <p>Mumbai · {second ? 120 : 150} guests · Wedding &amp; reception</p>
      <strong>{second ? "₹6,00,000" : "₹7,50,000"}</strong>
      <div className="split-line" />
      <div className="sample-split">
        <span>Pranav’s share<b>{second ? "₹2,40,000" : "₹3,00,000"}</b></span>
        <span>Siddhi’s share<b>{second ? "₹3,60,000" : "₹4,50,000"}</b></span>
      </div>
      <p>{second ? "Both accepted · 30 fewer guests brought the estimate down by ₹1,50,000." : "Siddhi requested a smaller gathering to keep the total within ₹6 lakh."}</p>
    </div>
    <button onClick={() => setSecond(!second)}>{second ? "← Compare with round 1" : "See the revised plan →"}</button>
  </section>
}

export default function Home() {
  const [session, setSession] = useState<Session | null | undefined>(undefined)
  useEffect(() => {
    let cancelled = false
    let unsubscribe: (() => void) | undefined
    void import("./api").then(({ authClient }) => {
      if (cancelled) return
      if (!authClient) return setSession(null)
      const { data: { subscription } } = authClient.auth.onAuthStateChange((_, current) => setSession(current))
      unsubscribe = () => subscription.unsubscribe()
    }).catch(() => { if (!cancelled) setSession(null) })
    return () => { cancelled = true; unsubscribe?.() }
  }, [])
  const metadata = session?.user.user_metadata
  const customPortrait = metadata?.samjhauta_portrait
  const portrait = typeof customPortrait === "string" && Object.hasOwn(portraits, customPortrait)
    ? customPortrait as Portrait
    : familyPortrait[metadata?.samjhauta_side === "dulha" ? "dulha" : "dulhan"]
  useEffect(() => {
    if (!("IntersectionObserver" in window) || matchMedia("(prefers-reduced-motion: reduce)").matches) return
    const observer = new IntersectionObserver(entries => {
      for (const entry of entries) {
        if (!entry.isIntersecting) continue
        entry.target.classList.add("in-view")
        observer.unobserve(entry.target)
      }
    }, { threshold: 0.2 })
    const blocks = document.querySelectorAll("[data-reveal]")
    for (const block of blocks) {
      block.classList.add("can-reveal")
      observer.observe(block)
    }
    return () => observer.disconnect()
  }, [])

  return <div className="marketing">
    <a className="home-skip" href="#main">Skip to content</a>
    <header className="home-header">
      <div className="home-width home-nav">
        <Brand />
        <nav aria-label="Main navigation">
          <a className="home-nav-extra" href="#how">How it works</a>
          <a className="home-nav-extra" href="#questions">Questions</a>
          {session ? <a className="home-profile" href="/profile" aria-label="Your profile"><WeddingAvatar portrait={portrait} size={44} /></a>
            : session === null && <a className="nav-signin" href="/signin">Sign in <ArrowRight size={16} aria-hidden="true" /></a>}
        </nav>
      </div>
    </header>
    <main id="main" className="home-width home-frame">

      <section className="home-hero" aria-labelledby="home-title">
        <div className="hero-copy">
          <h1 id="home-title">Two families.<br /><span>One wedding.</span></h1>
          <p className="hero-description">Compare two families’ priorities, see what each would pay and agree on a wedding plan in up to four rounds.</p>
          <div className="hero-actions">
            <a className="home-cta" href={session ? "/app" : "/signup"}>{session ? "Open your plans" : "Start a wedding plan"} <ArrowRight size={19} aria-hidden="true" /></a>
            <a className="hero-link" href="#how">How it works <ArrowDown size={16} aria-hidden="true" /></a>
          </div>
          <div className="hero-privacy-row">
            <p className="hero-privacy"><LockKeyhole size={17} aria-hidden="true" /> Your details stay private until both sides submit.</p>
          </div>
        </div>
        <Example />
      </section>

      <section className="home-together" aria-labelledby="together-title">
        <WeddingScene className="hero-art" />
        <div>
          <h2 id="together-title">Two yeses, one plan.</h2>
          <p>Review the venue, guest count and full cost together. If either family wants a change, compare another proposal. Only the round you both accept becomes your plan.</p>
        </div>
      </section>

      <section id="how" className="home-process" aria-labelledby="how-title">
        <div className="process-intro" data-reveal>
          <div>
            <h2 id="how-title">How it works</h2>
            <p>From a private invitation to a plan both families can review.</p>
          </div>
          <img src="/mandap-art/notebooks.jpg" width={1200} height={896} alt="" loading="lazy" />
        </div>
        <ol className="process-list" role="list">
          {steps.map(({ title, text }, index) => <li key={title}>
            <span className="process-number" aria-hidden="true">{index + 1}</span>
            <h3>{title}</h3>
            <p>{text}</p>
          </li>)}
        </ol>
      </section>

      <section id="questions" className="home-questions" aria-labelledby="questions-title">
        <div className="questions-heading">
          <Flower />
          <h2 id="questions-title">A few things to know</h2>
        </div>
        <div className="question-list">{questions.map(([question, answer]) => <details key={question}>
          <summary>{question}<Plus size={18} aria-hidden="true" /></summary>
          <p>{answer}</p>
        </details>)}</div>
      </section>

      <section className="home-end" aria-label="Get started">
        <h2>Ready to plan together?</h2>
        <a className="home-cta" href={session ? "/app" : "/signup"}>{session ? "Go to your workspace" : "Start a wedding plan"} <ArrowRight size={19} aria-hidden="true" /></a>
      </section>
      <footer className="home-footer"><Brand />{session ? <a href="/app">Your plans</a> : session === null && <a href="/signin">Sign in</a>}</footer>
    </main>
  </div>
}
