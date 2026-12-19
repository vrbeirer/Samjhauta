import { ArrowDown, ArrowRight, LockKeyhole, Plus } from "lucide-react"
import { useEffect, useState } from "react"
import type { Session } from "@supabase/supabase-js"
import { Brand } from "./brand"
import { familyPortrait, portraits, WeddingAvatar, type Portrait } from "./wedding-art"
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

const price = (paise: number) => "₹" + (paise / 100).toLocaleString("en-IN")

function Example() {
  const [guests, setGuests] = useState(150)
  const [revised, setRevised] = useState(false)
  const total = 30_000_000 + guests * 200_000
  const margin = 55_000_000 - total
  const second = guests === 120 && revised
  return <section className="example home-width" id="example" aria-labelledby="sample-title">
    <div data-reveal>
      <p className="kicker">Try a sample plan</p>
      <h2 id="sample-title">What if we invite <em>fewer guests?</em></h2>
      <p>Meera and Arjun want a Mumbai wedding and reception for ₹5,50,000. Their first proposal goes over budget.</p>
      <p>Move the slider to see how the guest list changes each family’s share.</p>
      <label htmlFor="guests">Guest count <strong>{guests}</strong></label>
      <input id="guests" type="range" min="80" max="200" step="5" value={guests}
        onChange={event => { setGuests(event.target.valueAsNumber); setRevised(false) }} />
      <div className="sample-scale"><span>80</span><span>200</span></div>
    </div>
    <div className="estimate" data-reveal>
      <div className="sample-head"><span>Meera &amp; Arjun</span><span>{second ? "Round 2" : guests === 150 ? "Round 1" : "Your estimate"}</span></div>
      <p>Estimated total</p>
      <output htmlFor="guests">{price(total)}</output>
      <div className="cost-track"><div style={{width: Math.min(100, total / 700_000) + "%"}} /><i /></div>
      <p className="sample-margin">{margin === 0 ? "Exactly on budget" : price(Math.abs(margin)) + (margin < 0 ? " over budget" : " under budget")}</p>
      <div className="sample-split">
        <span>Meera’s family · 60%<b>{price(total * 3 / 5)}</b></span>
        <span>Arjun’s family · 40%<b>{price(total * 2 / 5)}</b></span>
      </div>
      <p key={String(second)} className="sample-note" aria-live="polite">{second ? "Both accepted the 120-guest plan. The final estimate is ₹60,000 lower." : "Example costs include ₹3 lakh in fixed expenses and ₹2,000 per guest."}</p>
      <button onClick={() => { setRevised(!second); setGuests(second ? 150 : 120) }}>{second ? "← Compare with round 1" : "See the revised plan →"}</button>
    </div>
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
          <a className="home-nav-extra" href="#example">Sample plan</a>
          <a className="home-nav-extra" href="#how">How it works</a>
          <a className="home-nav-extra" href="#questions">Questions</a>
          {session ? <a className="home-profile" href="/profile" aria-label="Your profile"><WeddingAvatar portrait={portrait} size={44} /></a>
            : session === null && <a className="nav-signin" href="/signin">Sign in <ArrowRight size={16} aria-hidden="true" /></a>}
        </nav>
      </div>
    </header>
    <main id="main">
      <section className="home-hero" aria-labelledby="home-title">
        <picture>
          <source media="(max-width: 640px)" srcSet="/wedding-table-small.webp" />
          <img src="/wedding-table.webp" alt="A couple holding hands beside marigolds and wedding silks" fetchPriority="high" />
        </picture>
        <div className="home-width hero-copy">
          <h1 id="home-title"><span>Two families.</span> <span><em>One wedding.</em></span></h1>
          <p className="hero-description">Bring both families’ budgets, guest lists and wedding traditions into a plan you can agree on together.</p>
          <div className="hero-actions">
            <a className="home-cta" href={session ? "/app" : "/signup"}>{session ? "Open your plans" : "Start a wedding plan"} <ArrowRight size={19} aria-hidden="true" /></a>
            <a className="hero-link" href="#example">Try a sample <ArrowDown size={17} aria-hidden="true" /></a>
          </div>
        </div>
        <div className="home-width hero-foot">
          <p><LockKeyhole size={15} aria-hidden="true" /> Private until both families submit</p>
          <a href="#how">How it works <span aria-hidden="true" /></a>
        </div>
      </section>
      <Example />
      <section id="how" className="home-process" aria-labelledby="how-title">
        <div className="home-width process-layout">
          <div className="process-image" data-reveal>
            <img src="/planning-table.webp" width={1152} height={864} alt="Two notebooks and tea set out for a family planning conversation" loading="lazy" />
          </div>
          <div>
            <p className="kicker">From invitation to agreement</p>
            <h2 id="how-title">How it works</h2>
            <ol className="process-list" role="list">
              {steps.map(({ title, text }, index) => <li key={title} data-reveal>
                <span aria-hidden="true">0{index + 1}</span>
                <div><h3>{title}</h3><p>{text}</p></div>
              </li>)}
            </ol>
          </div>
        </div>
      </section>
      <section id="questions" className="home-questions home-width" aria-labelledby="questions-title" data-reveal>
        <div><p className="kicker">Before you start</p><h2 id="questions-title">A few things <em>to know</em></h2></div>
        <div className="question-list">{questions.map(([question, answer]) => <details key={question}>
          <summary>{question}<Plus size={18} aria-hidden="true" /></summary>
          <p>{answer}</p>
        </details>)}</div>
      </section>
      <section className="home-end" aria-label="Get started">
        <div data-reveal>
          <h2>One plan. <em>Two yeses.</em></h2>
          <p>Start with your city. Invite the other family when you’re ready.</p>
          <a className="home-cta" href={session ? "/app" : "/signup"}>{session ? "Go to your workspace" : "Start a wedding plan"} <ArrowRight size={19} aria-hidden="true" /></a>
        </div>
      </section>
    </main>
    <footer className="home-footer home-width"><Brand /><a href="#main">Back to top ↑</a></footer>
  </div>
}
