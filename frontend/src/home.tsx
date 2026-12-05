import { ArrowDown, ArrowRight, LockKeyhole, Minus, Plus } from "lucide-react"
import { useEffect, useState } from "react"
import { Brand } from "./brand"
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
  ["How are venue costs checked?", "Samjhauta uses published venue tariffs where available. If there’s no usable quote, the price check can be retried."],
  ["What if the two sides can’t agree?", "Samjhauta looks for a fit within the limits you both set. When it can’t find one, it records which constraints are still unresolved."],
]

const promise = ["Make room for both families.", "Keep the wedding at the centre."]

export default function Home() {
  const [step, setStep] = useState(0)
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
    <main id="main">
      <section className="home-width home-hero" aria-labelledby="home-title">
        <div className="hero-copy">
          <p className="hero-context"><span aria-hidden="true" /> Wedding planning for both sides</p>
          <h1 id="home-title">Two families.<br /><span>One wedding.</span></h1>
          <p className="hero-description">Decide what matters to your family, hear the other side, and find a wedding plan you can both say yes to.</p>
          <div className="hero-actions">
            <a className="home-cta" href="/signup">Start a wedding plan <ArrowRight size={19} aria-hidden="true" /></a>
            <a className="hero-link" href="#how">How it works <ArrowDown size={16} aria-hidden="true" /></a>
          </div>
          <p className="hero-privacy"><LockKeyhole size={17} aria-hidden="true" /> Your details stay private until both sides submit.</p>
        </div>
        <div className="hero-photo">
          <img src="/wedding-table.webp" width="1536" height="1024" fetchPriority="high"
            srcSet="/wedding-table-small.webp 768w, /wedding-table.webp 1536w"
            sizes="(max-width: 47rem) calc(100vw - 2.75rem), (max-width: 80rem) 45vw, 34rem"
            alt="Two hands beside marigolds and Banarasi silk at an Indian wedding" />
          <span className="photo-rule" aria-hidden="true" />
        </div>
      </section>

      <section className="home-promise" aria-label="Planning together">
        <p className="home-width promise-copy" data-reveal>
          {promise.map((line, lineIndex) => <span className="promise-line" key={line}>
            {line.split(" ").map((word, wordIndex) => <span key={wordIndex}
              style={{ transitionDelay: `${(lineIndex * 6 + wordIndex) * 48}ms` }}>{word} </span>)}
          </span>)}
        </p>
      </section>

      <section id="how" className="home-width home-process" aria-labelledby="how-title">
        <div className="process-image" data-reveal>
          <img src="/planning-table.webp" alt="Two open notebooks and brass cups on a wooden table" width="1152" height="864" loading="lazy" />
        </div>
        <div className="process-content" data-reveal>
          <h2 id="how-title">How it works</h2>
          <ol className="process-list">
            {steps.map(({ title, text }, index) => <li key={title}>
              <button type="button" aria-expanded={step === index} aria-controls={`step-${index}`} onClick={() => setStep(index)}>
                <span className="step-index" aria-hidden="true">{String(index + 1).padStart(2, "0")}</span>
                <span>{title}</span>
                {step === index ? <Minus size={18} aria-hidden="true" /> : <Plus size={18} aria-hidden="true" />}
              </button>
              <p id={`step-${index}`} hidden={step !== index}>{text}</p>
            </li>)}
          </ol>
        </div>
      </section>

      <section id="questions" className="home-questions" aria-labelledby="questions-title">
        <div className="home-width question-layout">
          <h2 id="questions-title">A few things to know</h2>
          <div>{questions.map(([question, answer]) => <details key={question}>
            <summary>{question}<Plus size={18} aria-hidden="true" /></summary>
            <p>{answer}</p>
          </details>)}</div>
        </div>
      </section>

      <section className="home-end" aria-label="Get started">
        <span className="brand-mark" aria-hidden="true" />
        <h2>Ready to plan together?</h2>
        <a className="home-cta" href="/signup">Start a wedding plan <ArrowRight size={19} aria-hidden="true" /></a>
      </section>
    </main>
    <footer className="home-width home-footer"><Brand /><a href="/signin">Sign in</a></footer>
  </div>
}
