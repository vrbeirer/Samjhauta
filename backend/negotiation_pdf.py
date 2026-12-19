from io import BytesIO
from urllib.parse import quote
from unicodedata import category, normalize
from xml.sax.saxutils import escape

from reportlab.graphics.shapes import Drawing, Rect
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import (
    KeepTogether,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    PageBreak,
    Table,
    TableStyle,
)

from backend.agents.schemas import GapReport, NegotiationRound, Plan
from backend.result_engine import ResultFacts
from backend.submissions import SideSubmission
from backend.wedding_rounds import WeddingRound

PLUM = colors.HexColor("#154D40")
GOLD = colors.HexColor("#805D29")
CREAM = colors.HexColor("#FFFCF5")
INK = colors.HexColor("#233C35")
BODY = ParagraphStyle(
    "Body", fontName="Helvetica", fontSize=10, leading=15, textColor=INK, spaceAfter=5
)
SECTION = ParagraphStyle(
    "Section",
    fontName="Times-Bold",
    fontSize=17,
    leading=21,
    textColor=PLUM,
    spaceBefore=12,
    spaceAfter=6,
    keepWithNext=True,
)
TITLE = ParagraphStyle(
    "Title",
    fontName="Times-Roman",
    fontSize=34,
    leading=38,
    textColor=PLUM,
    alignment=TA_CENTER,
    spaceAfter=7,
)
SUBTITLE = ParagraphStyle(
    "Subtitle", parent=BODY, alignment=TA_CENTER, textColor=GOLD, spaceAfter=15
)
STATE_LABEL = {
    "CREATED": "Collecting submissions",
    "BOTH_SIDES_SUBMITTED": "Submissions received",
    "VENDOR_GROUNDING": "Checking venue prices",
    "NEGOTIATING": "Negotiation in progress",
    "ACCEPTED": "Plan fits submissions",
    "FLAGGED_GAP": "Needs review",
}


def side_label(side: str, member_names: dict[str, str]) -> str:
    return member_names.get(side, f"{side.title()}’s side")


def pdf_disposition(names: dict[str, str]) -> str:
    def slug(side: str) -> str:
        name = normalize("NFC", names.get(side, side))
        clean = "".join(
            c if c.isalnum() or category(c).startswith("M") else " " for c in name
        )
        return "_".join(clean.split()).encode()[:96].decode(errors="ignore") or side

    filename = f"samjhauta_between_{slug('dulha')}_and_{slug('dulhan')}.pdf"
    if filename.isascii():
        return f'attachment; filename="{filename}"'
    return (
        f"""attachment; filename="samjhauta.pdf"; filename*=UTF-8''{quote(filename)}"""
    )


def money(paise: int) -> str:
    rupees, cents = divmod(paise, 100)
    digits = str(rupees)
    groups = [digits[-3:]]
    for end in range(len(digits) - 3, 0, -2):
        groups.append(digits[max(0, end - 2) : end])
    return "INR " + ",".join(reversed(groups)) + (f".{cents:02d}" if cents else "")


def paragraph(text: str, style: ParagraphStyle = BODY) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


def item(label: str, value: str) -> Paragraph:
    return Paragraph(
        f"<b>{escape(label)}</b> &nbsp; {escape(value).replace(chr(10), '<br/>')}", BODY
    )


def plan_items(plan: Plan, member_names: dict[str, str]) -> list[Paragraph]:
    cost = (
        "Published venue rent"
        if plan.cost_basis == "venue_rental"
        else "Estimated function cost"
    )
    return [
        item("Venue", plan.venue_type),
        item("Guests", f"{plan.guest_count:,}"),
        item(cost, money(plan.total_paise)),
        item(side_label("dulhan", member_names), money(plan.dulhan_contribution_paise)),
        item(side_label("dulha", member_names), money(plan.dulha_contribution_paise)),
        *(
            item(function.title(), money(amount))
            for function, amount in plan.allocations_paise.items()
        ),
    ]


SAGE = colors.HexColor("#E7F0EB")
AMBER = colors.HexColor("#C6924F")
LIGHT = ParagraphStyle("Light", parent=BODY, textColor=colors.white, spaceAfter=0)
SMALL = ParagraphStyle("Small", parent=BODY, fontSize=9, leading=13, spaceAfter=0)
IMPACT = ParagraphStyle(
    "Impact", parent=LIGHT, fontName="Times-Bold", fontSize=22, leading=27
)
SIDES = ("dulha", "dulhan")


def panel(rows, widths, *, dark=False, padding=10):
    return Table(
        rows,
        colWidths=widths,
        style=TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), PLUM if dark else SAGE),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), padding),
                ("BOTTOMPADDING", (0, 0), (-1, -1), padding),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
            ]
        ),
    )


def meter(part: int, total: int, width: int, height=6, background=SAGE):
    bar = Drawing(width, height)
    bar.add(Rect(0, 0, width, height, fillColor=background, strokeColor=None))
    if total > 0:
        bar.add(
            Rect(0, 0, width * part / total, height, fillColor=PLUM, strokeColor=None)
        )
    return bar


def round_card(
    entry: WeddingRound, previous: WeddingRound | None, names: dict[str, str], peak: int
):
    plan = entry.proposal
    details = f"{plan.venue}, {plan.city}  ·  {plan.guests:,} guests"
    if previous:
        delta = plan.total_paise - previous.proposal.total_paise
        details += "  ·  " + (
            money(abs(delta)) + (" less" if delta < 0 else " more")
            if delta
            else "Same total"
        )
    details += "\n" + "  ·  ".join(event.title() for event in plan.functions)
    answers = []
    for family in SIDES:
        answer = entry.responses.get(family)
        decision = (
            ("Accepted" if answer.action == "confirm" else "Changes requested")
            if answer
            else "Pending"
        )
        answers.append(item(side_label(family, names), decision))
    return KeepTogether(
        [
            panel(
                [
                    [
                        [
                            item(f"Round {entry.number}", money(plan.total_paise)),
                            meter(plan.total_paise, peak, 166, 5, colors.white),
                        ],
                        paragraph(details, SMALL),
                    ]
                ],
                [195, 271],
                padding=12,
            ),
            Table(
                [answers],
                colWidths=[233, 233],
                style=TableStyle(
                    [
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                        ("TOPPADDING", (0, 0), (-1, -1), 7),
                    ]
                ),
            ),
            Spacer(1, 6),
        ]
    )


def budget_table(entry: WeddingRound) -> Table:
    origins = {"quoted": "Quoted", "entered": "Family entry", "estimated": "Estimate"}
    plan = entry.proposal
    rows = []
    for cost in plan.costs:
        rows.append(
            [
                paragraph(cost.category.title()),
                paragraph(origins[cost.provenance], SMALL),
                meter(cost.amount_paise, plan.total_paise, 122),
                money(cost.amount_paise),
            ]
        )
    return Table(
        rows,
        colWidths=[95, 96, 138, 137],
        style=TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
                ("TEXTCOLOR", (0, 0), (-1, -1), INK),
                ("LINEBELOW", (0, 0), (-1, -1), 0.5, SAGE),
                ("TOPPADDING", (0, 0), (-1, -1), 8),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
            ]
        ),
    )


def final_plan(entry: WeddingRound, state: str, names: dict[str, str]):
    plan = entry.proposal
    accepted = state == "ACCEPTED"
    heading = (
        "Both families accepted"
        if accepted
        else "No agreement"
        if state == "FLAGGED_GAP"
        else "Awaiting agreement"
    )
    split = plan.contributions_paise
    return [
        PageBreak(),
        paragraph("Agreed wedding plan" if accepted else "Latest proposal", TITLE),
        paragraph(f"{plan.venue}  ·  {plan.city}  ·  {plan.guests:,} guests", SUBTITLE),
        panel(
            [
                [
                    [
                        paragraph("ESTIMATED TOTAL", LIGHT),
                        paragraph(money(plan.total_paise), IMPACT),
                    ],
                    paragraph(
                        "   /   ".join(value.title() for value in plan.functions), LIGHT
                    ),
                ]
            ],
            [226, 240],
            dark=True,
            padding=15,
        ),
        paragraph("How the cost is shared", SECTION),
        meter(split["dulha"], plan.total_paise, 466, 10, AMBER),
        Spacer(1, 6),
        panel(
            [
                [
                    [
                        paragraph(
                            family.title() + "  ·  " + side_label(family, names), SMALL
                        ),
                        item(money(split[family]), ""),
                    ]
                    for family in SIDES
                ]
            ],
            [233, 233],
        ),
        Spacer(1, 8),
        paragraph(
            money(abs(plan.remaining_paise))
            + (" remaining" if plan.remaining_paise >= 0 else " over budget"),
            SMALL,
        ),
        paragraph("Cost breakdown", SECTION),
        budget_table(entry),
        Spacer(1, 10),
        paragraph("Confirm availability, taxes and final charges with vendors.", SMALL),
        *[
            item(line.category.title() + " source", source)
            for line in plan.costs
            for source in line.sources
        ],
        *[paragraph(reason, SMALL) for reason in plan.blockers],
        Spacer(1, 16),
        panel(
            [
                [
                    paragraph("Round " + str(entry.number), LIGHT),
                    paragraph(heading, IMPACT),
                ]
            ],
            [100, 366],
            dark=True,
            padding=14,
        ),
    ]


def wedding_page(canvas, document) -> None:
    width, height = A4
    canvas.saveState()
    canvas.setFillColor(CREAM)
    canvas.rect(0, 0, width, height, fill=1, stroke=0)
    canvas.setStrokeColor(GOLD)
    canvas.setLineWidth(0.6)
    canvas.roundRect(22, 22, width - 44, height - 44, 15, fill=0, stroke=1)
    canvas.setFillColor(PLUM)
    canvas.setFont("Times-Bold", 14)
    canvas.drawCentredString(width / 2, height - 50, "Samjhauta")
    for center in (width / 2 - 66, width / 2 + 66):
        for rotation in (0, 45, 90, 135):
            canvas.saveState()
            canvas.translate(center, height - 46)
            canvas.rotate(rotation)
            canvas.ellipse(-2.5, -10, 2.5, 10, fill=0, stroke=1)
            canvas.restoreState()
    canvas.setFont("Helvetica", 8)
    canvas.drawString(48, 39, "SAMJHAUTA  /  PLANNING AID. NO BINDING AGREEMENT.")
    canvas.drawRightString(width - 48, 39, str(document.page))
    canvas.setFont("Helvetica", 7)
    canvas.drawString(
        48,
        28,
        "Linked accounts can access the negotiation. Deleting it removes in-app access for both.",
    )
    canvas.restoreState()


def wedding_pdf(
    city: str,
    state: str,
    side: str,
    submission: SideSubmission | None,
    rounds: list[NegotiationRound],
    outcome: Plan | GapReport | None,
    host_name: str | None = None,
    member_names: dict[str, str] | None = None,
    facts: ResultFacts | None = None,
    summary_only: bool = False,
    wedding_rounds: list[WeddingRound] | None = None,
) -> bytes:
    member_names = member_names or {}
    output = BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        leftMargin=56,
        rightMargin=56,
        topMargin=74,
        bottomMargin=55,
        title="Samjhauta | Wedding negotiation",
    )
    history = sorted(wedding_rounds or [], key=lambda entry: entry.number)
    latest = history[-1] if history else None
    other = "dulhan" if side == "dulha" else "dulha"
    downloader = side_label(side, member_names)
    title = (
        " & ".join(member_names[key] for key in SIDES)
        if all(key in member_names for key in SIDES)
        else "Wedding plan"
    )
    identity = [
        [
            [paragraph("YOUR SIDE", LIGHT), paragraph(side.title(), IMPACT)],
            [paragraph("DOWNLOADED BY", LIGHT), paragraph(downloader, LIGHT)],
        ]
    ]
    if host_name:
        identity[0].append(
            [
                paragraph(f"INVITATION FROM {other.upper()}", LIGHT),
                paragraph(host_name, LIGHT),
            ]
        )
    story = [
        paragraph(title, TITLE),
        paragraph(
            "WEDDING PLAN   /   " + (latest.proposal.city if latest else city), SUBTITLE
        ),
        panel(
            identity,
            [108, 176, 182] if host_name else [170, 296],
            dark=True,
            padding=14,
        ),
    ]
    if latest:
        story.append(paragraph("Your rounds", SECTION))
        previous = None
        peak = max(entry.proposal.total_paise for entry in history)
        for entry in history:
            story.append(round_card(entry, previous, member_names, peak))
            previous = entry
        if not summary_only and submission:
            story.append(paragraph("Your original preferences", SECTION))
            story.append(
                panel(
                    [
                        [
                            [
                                item("Limit", money(submission.budget_paise)),
                                item(
                                    "Guests",
                                    f"{submission.minimum_guest_count:,}–{submission.guest_count:,}",
                                ),
                                item("Venue", submission.venue_preference),
                            ],
                            [
                                item(
                                    "Functions", ", ".join(submission.functions).title()
                                ),
                                item(
                                    "Required",
                                    ", ".join(submission.required_functions).title()
                                    or "None",
                                ),
                            ],
                        ]
                    ],
                    [233, 233],
                )
            )
            if submission.flexibility_notes:
                story.append(item("Notes", submission.flexibility_notes))
        story.extend(final_plan(latest, state, member_names))
        doc.build(story, onFirstPage=wedding_page, onLaterPages=wedding_page)
        return output.getvalue()
    if rounds:
        story.append(paragraph("Round summary", SECTION))
        for entry in sorted(rounds, key=lambda entry: entry.round_number):
            story.append(item(f"Round {entry.round_number}", entry.mediator_note))
    story.append(paragraph(STATE_LABEL[state], SECTION))
    if isinstance(outcome, Plan):
        story.extend(
            [
                paragraph(
                    "Venue rental estimate"
                    if outcome.cost_basis == "venue_rental"
                    else "Historical estimate",
                    SECTION,
                ),
                *plan_items(outcome, member_names),
            ]
        )
    elif isinstance(outcome, GapReport):
        story.extend(
            [
                paragraph("Negotiation outcome", SECTION),
                paragraph(outcome.explanation),
                item(
                    "Unresolved",
                    ", ".join(
                        value.replace("_", " ")
                        for value in outcome.conflicting_constraints
                    ),
                ),
            ]
        )
    if facts and facts.quotes:
        story.append(paragraph("Published pricing", SECTION))
        story.append(
            paragraph(
                "Amounts use the upper end of each published range. Confirm dates, availability, taxes and extras with the venue."
            )
        )
        for quote in facts.quotes:
            if quote.source:
                story.append(
                    item(
                        f"{quote.function.title()} · {quote.source_updated_at:%d %b %Y}",
                        quote.source,
                    )
                )

    if summary_only:
        doc.build(story, onFirstPage=wedding_page, onLaterPages=wedding_page)
        return output.getvalue()
    story.append(paragraph("Your family’s submission", SECTION))
    if submission:
        story.extend(
            [
                item("Maximum contribution", money(submission.budget_paise)),
                item(
                    "Guest range",
                    f"{submission.minimum_guest_count:,}–{submission.guest_count:,}",
                ),
                item(
                    "Functions",
                    ", ".join(value.title() for value in submission.functions),
                ),
                item(
                    "Required functions",
                    ", ".join(value.title() for value in submission.required_functions)
                    or "None",
                ),
                item("Venue preference", submission.venue_preference),
            ]
        )
        if submission.flexibility_notes:
            story.append(item("Flexibility notes", submission.flexibility_notes))
    else:
        story.append(paragraph("Your side has not submitted its preferences yet."))
    for round_ in sorted(rounds, key=lambda entry: entry.round_number):
        story.append(Spacer(1, 4))
        story.append(
            KeepTogether(
                [
                    paragraph(f"Round {round_.round_number}", SECTION),
                    *plan_items(round_.proposal, member_names),
                ]
            )
        )
        for family, reaction in round_.side_reactions.items():
            decision = "Accepted" if reaction.accepted else "Raised concerns"
            story.append(
                item(side_label(family, member_names), f"{decision}. {reaction.reason}")
            )

    doc.build(story, onFirstPage=wedding_page, onLaterPages=wedding_page)
    return output.getvalue()
