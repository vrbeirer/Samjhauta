import "./brand.css"

export function Brand() {
  return <a href="/" className="wordmark" aria-label="Samjhauta home">
    <span className="brand-mark" aria-hidden="true" />
    <span>Samjhauta<span className="wordmark-period">.</span></span>
  </a>
}
