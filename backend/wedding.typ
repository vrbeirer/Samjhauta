#let pine = rgb("#154d40")
#let gold = rgb("#805d29")
#let sage = rgb("#e7f0eb")
#set document(title: "Samjhauta | Wedding negotiation")
#set page(
  paper: "a4", fill: rgb("#fffcf5"), margin: (x: 56pt, top: 74pt, bottom: 65pt),
  background: rect(width: 92%, height: 95%, radius: 15pt, stroke: 0.6pt + gold),
  header: align(center, text(14pt, pine, weight: "bold")[◇  Samjhauta  ◇]),
  footer: text(8pt, pine)[
    SAMJHAUTA  /  PLANNING AID. NO BINDING AGREEMENT. #h(1fr) #context counter(page).display() \
    Linked accounts can access the negotiation. Deleting it removes in-app access for both.
  ],
)
#set text(font: "Libertinus Serif", size: 11pt, fill: pine, ligatures: false)
#set par(leading: 4pt, spacing: 5pt)
#let draw(node) = {
  let k = node.kind
  if k == "break" { pagebreak() }
  else if k == "title" { align(center, text(31pt, node.text)) }
  else if k == "subtitle" { align(center, text(gold, node.text)) }
  else if k == "section" { block(above: 14pt, below: 7pt, sticky: true, text(17pt, node.text)) }
  else if k == "impact" { text(19pt, weight: "bold", node.text) }
  else if k == "small" { text(9pt, node.text) }
  else if k == "item" { [#strong(node.label)  #node.text] }
  else if k == "card" {
    block(width: 100%, breakable: false, node.children.map(draw).join(parbreak()))
  } else if k == "panel" {
    block(width: 100%, fill: if node.dark { pine } else { sage }, inset: 12pt, radius: 4pt, breakable: false)[
      #set text(fill: white) if node.dark
      #grid(columns: (1fr,) * node.cells.len(), gutter: 12pt,
        ..node.cells.map(cell => cell.map(draw).join(parbreak())))
    ]
  } else if k == "answers" {
    grid(columns: (1fr, 1fr), gutter: 12pt, ..node.cells.map(draw))
  } else if k == "meter" {
    let ht = if node.split { 9pt } else { 5pt }
    block(width: 100%, height: ht, fill: if node.split { rgb("#c6924f") } else { rgb("#dae5df") },
      rect(width: node.ratio * 100%, height: ht, fill: pine))
  } else if k == "budget" {
    table(columns: (1fr, 1fr, 1.3fr, 1.3fr), align: (left, left, left, right),
      stroke: (bottom: 0.5pt + sage), inset: 7pt, ..node.rows.flatten().map(draw))
  } else { node.text }
}
#for node in json(bytes(sys.inputs.story)) {
  draw(node)
  parbreak()
}
