from io import BytesIO
from urllib.parse import quote
from unicodedata import category, normalize
from xml.sax.saxutils import escape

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


def budget_table(entry: WeddingRound) -> Table:
    origins = {"quoted": "Quoted", "entered": "Family entry", "estimated": "Estimate"}
    rows = [["Category", "Pricing basis", "Amount"]]
    for cost in entry.proposal.costs:
        rows.append(
            [
                paragraph(cost.category.title()),
                paragraph(origins[cost.provenance] + " · " + cost.explanation),
                money(cost.amount_paise),
            ]
        )
    rows.append(["Total", "", money(entry.proposal.total_paise)])
    return Table(
        rows,
        colWidths=[98, 236, 132],
        repeatRows=1,
        style=TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ALIGN", (-1, 0), (-1, -1), "RIGHT"),
                ("TEXTCOLOR", (0, 0), (-1, -1), INK),
                (
                    "ROWBACKGROUNDS",
                    (0, 1),
                    (-1, -2),
                    [colors.white, colors.HexColor("#EEF3ED")],
                ),
                ("BACKGROUND", (0, 0), (-1, 0), PLUM),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, -1), (-1, -1), "Helvetica-Bold"),
                ("LINEABOVE", (0, -1), (-1, -1), 1, GOLD),
                ("TOPPADDING", (0, 0), (-1, -1), 12),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
            ]
        ),
    )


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
    latest = wedding_rounds[-1] if wedding_rounds else None
    story = [
        paragraph(
            ("Wedding plan summary" if latest else "Venue estimate")
            if summary_only
            else "Wedding negotiation",
            TITLE,
        ),
        paragraph(
            (latest.proposal.city if latest else city)
            if summary_only
            else f"{city}  ·  {STATE_LABEL[state]}  ·  {side_label(side, member_names)}",
            SUBTITLE,
        ),
    ]
    story.append(paragraph(f"Downloaded by {side_label(side, member_names)}", SUBTITLE))
    if host_name:
        story.append(paragraph(f"Invitation from {host_name}", SUBTITLE))
    if latest:
        latest_plan = latest.proposal
        story[0] = paragraph(
            " & ".join(
                side_label(family, member_names) for family in ("dulha", "dulhan")
            ),
            TITLE,
        )
        story[1] = paragraph(
            f"WEDDING PLAN   /   {latest_plan.city}   /   ROUND {latest.number}",
            SUBTITLE,
        )
        story.extend(
            [
                paragraph(
                    f"Both families accepted round {latest.number}"
                    if state == "ACCEPTED"
                    else "Latest proposal · agreement pending"
                    if state != "FLAGGED_GAP"
                    else "No agreement after four rounds",
                    SECTION,
                ),
                item("City and venue", f"{latest_plan.city} · {latest_plan.venue}"),
                item(
                    "Guests and functions",
                    f"{latest_plan.guests:,} · {', '.join(latest_plan.functions)}",
                ),
                paragraph("Estimated cost and contributions", SECTION),
                item("Full planning budget", money(latest_plan.total_paise)),
                item(
                    "Remaining budget"
                    if latest_plan.remaining_paise >= 0
                    else "Over budget",
                    money(abs(latest_plan.remaining_paise)),
                ),
                *[
                    item(
                        side_label(family, member_names),
                        money(share) + " contribution",
                    )
                    for family, share in latest_plan.contributions_paise.items()
                ],
            ]
        )
        if latest_plan.blockers:
            story.append(item("Needs attention", " ".join(latest_plan.blockers)))
        story.append(paragraph("How the plan evolved", SECTION))
        previous = None
        for entry in wedding_rounds or []:
            proposal = entry.proposal
            changes = " ".join(entry.changes)
            if previous:
                difference = proposal.total_paise - previous.total_paise
                if difference:
                    changes = changes.replace(
                        "Full budget changed from the previous round.",
                        money(abs(difference))
                        + (" less than" if difference < 0 else " more than")
                        + " the previous round.",
                    )
            previous = proposal
            decisions = [
                f"{side_label(family, member_names)} "
                + ("accepted" if answer.action == "confirm" else "requested changes")
                for family, answer in entry.responses.items()
            ]
            story.append(
                KeepTogether(
                    [
                        item(
                            f"Round {entry.number}",
                            f"{proposal.city} · {proposal.guests:,} guests · {money(proposal.total_paise)}",
                        ),
                        paragraph(changes),
                        paragraph("   /   ".join(decisions) or "Awaiting responses"),
                        Spacer(1, 7),
                    ]
                )
            )
        story.extend(
            [
                PageBreak(),
                paragraph("Wedding budget", TITLE),
                paragraph(
                    f"{latest_plan.venue} · {latest_plan.city} · Round {latest.number}",
                    SUBTITLE,
                ),
                budget_table(latest),
                Spacer(1, 14),
                paragraph("Before booking", SECTION),
                paragraph(
                    "Confirm dates, taxes and final charges with each vendor. Estimates and family entries are planning amounts."
                ),
                *[
                    item(line.category.title() + " source", source)
                    for line in latest_plan.costs
                    for source in line.sources
                ],
            ]
        )
    elif isinstance(outcome, Plan):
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
    if summary_only and rounds and not latest:
        story.append(paragraph("Round summary", SECTION))
        for entry in rounds:
            story.append(item(f"Round {entry.round_number}", entry.mediator_note))
    if summary_only:
        doc.build(story, onFirstPage=wedding_page, onLaterPages=wedding_page)
        return output.getvalue()
    if latest:
        story.append(PageBreak())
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
    for round_ in reversed(rounds):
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
        story.append(item("Mediator’s note", round_.mediator_note))
    doc.build(story, onFirstPage=wedding_page, onLaterPages=wedding_page)
    return output.getvalue()
