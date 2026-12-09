import { ArrowDown, ArrowRight, LockKeyhole, Plus } from "lucide-react"
import { useEffect } from "react"
import { Brand } from "./brand"
import { Flower, MandapCrown, portraits, WeddingAvatar, WeddingScene, type Portrait } from "./wedding-art"
import "./home.css"

const steps = [
  { title: "Open a wedding plan", text: "Choose the wedding city and your side, then send the other family a private invitation." },
  { title: "Set your own priorities", text: "Each family enters its maximum contribution, guest range, preferred venue, and the functions it wants to include." },
  { title: "See where you agree", text: "Once both sides submit, both can read the details. Samjhauta checks available venue prices and looks for a plan that fits the limits you set." },
]

const questions = [
  ["Who can see our budget?", "Before both submissions are saved, only your side can view its budget and other details. Once both sides have submitted, both families can see them and editing closes."],
  ["How does the other family join?", "Send them the private invitation link from your workspace. They’ll need to sign in or verify their email before they can use it."],
  ["What can we plan here?", "Choose one city and plan for the engagement, sangeet, wedding, or reception. Set a guest range, a venue preference, and a contribution limit for your side."],
  ["Can I edit my answers?", "Yes. You can update your answers until the second submission is saved."],
  ["How are venue costs checked?", "Samjhauta uses published venue tariffs where available. If a full quote is missing, both families can compare the terms they submitted."],
  ["What if the two sides can’t agree?", "Samjhauta looks for a fit within the limits you both set. When it can’t find one, it records which constraints are still unresolved."],
]

export default function Home() {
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
          <a className="nav-signin" href="/signin">Sign in <ArrowRight size={16} aria-hidden="true" /></a>
        </nav>
      </div>
    </header>
    <main id="main" className="home-width home-frame mandap-frame">
      <MandapCrown />
      <section className="home-hero" aria-labelledby="home-title">
        <div className="hero-copy">
          <h1 id="home-title">Two families.<br /><span>One wedding.</span></h1>
          <p className="hero-description">Decide what matters to your family, hear the other side, and find a wedding plan you can both say yes to.</p>
          <div className="hero-actions">
            <a className="home-cta" href="/signup">Start a wedding plan <ArrowRight size={19} aria-hidden="true" /></a>
            <a className="hero-link" href="#how">How it works <ArrowDown size={16} aria-hidden="true" /></a>
          </div>
          <div className="hero-privacy-row">
            <div className="hero-family-portraits">
              {(Object.keys(portraits) as Portrait[]).map(portrait =>
                <WeddingAvatar key={portrait} portrait={portrait} size={40} alt={portraits[portrait]} />)}
            </div>
            <p className="hero-privacy"><LockKeyhole size={17} aria-hidden="true" /> Your details stay private until both sides submit.</p>
          </div>
        </div>
        <WeddingScene className="hero-art" priority />
      </section>

      <section className="home-together" aria-labelledby="together-title">
        <div className="together-illustration">
          <img src="/mandap-art/families.jpg" width={1200} height={896}
            alt="Elders from the two families chatting over chai" loading="lazy" />
        </div>
        <div>
          <h2 id="together-title">Begin with what you share.</h2>
          <p>See where your families agree on the celebration and what you still need to decide together.</p>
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
        <a className="home-cta" href="/signup">Start a wedding plan <ArrowRight size={19} aria-hidden="true" /></a>
      </section>
      <footer className="home-footer"><Brand /><a href="/signin">Sign in</a></footer>
    </main>
  </div>
}
