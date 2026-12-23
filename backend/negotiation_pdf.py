import json
from pathlib import Path
from urllib.parse import quote
from unicodedata import category, normalize

import typst

from backend.agents.schemas import GapReport, NegotiationRound, Plan
from backend.result_engine import ResultFacts
from backend.submissions import SideSubmission
from backend.wedding_rounds import WeddingRound

TEMPLATE = Path(__file__).with_name("wedding.typ")
SIDES = ("dulha", "dulhan")


def render(story: list) -> bytes:
    # All participant input travels as data, never as Typst source.
    return typst.compile(
        TEMPLATE,
        sys_inputs={"story": json.dumps(story, ensure_ascii=False)},
        ignore_system_fonts=True,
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


def paragraph(text: str, style="body"):
    return {"kind": style, "text": text}


def item(label: str, value: str):
    return {"kind": "item", "label": label, "text": value}


def plan_items(plan: Plan, member_names: dict[str, str]) -> list[dict]:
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


def panel(cells, *, dark=False):
    return {"kind": "panel", "cells": cells, "dark": dark}


def meter(part: int, total: int, split=False):
    return {"kind": "meter", "ratio": part / total if total else 0, "split": split}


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
    return {
        "kind": "card",
        "children": [
            panel(
                [
                    [
                        item(f"Round {entry.number}", money(plan.total_paise)),
                        meter(plan.total_paise, peak),
                    ],
                    [paragraph(details, "small")],
                ]
            ),
            {"kind": "answers", "cells": answers},
        ],
    }


def budget_table(entry: WeddingRound):
    origins = {"quoted": "Quoted", "entered": "Family entry", "estimated": "Estimate"}
    plan = entry.proposal
    return {
        "kind": "budget",
        "rows": [
            [
                paragraph(cost.category.title()),
                paragraph(origins[cost.provenance], "small"),
                meter(cost.amount_paise, plan.total_paise),
                paragraph(money(cost.amount_paise)),
            ]
            for cost in plan.costs
        ],
    }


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
        {"kind": "break"},
        paragraph("Agreed wedding plan" if accepted else "Latest proposal", "title"),
        paragraph(
            f"{plan.venue}  ·  {plan.city}  ·  {plan.guests:,} guests", "subtitle"
        ),
        panel(
            [
                [
                    paragraph("ESTIMATED TOTAL"),
                    paragraph(money(plan.total_paise), "impact"),
                ],
                [paragraph("   /   ".join(value.title() for value in plan.functions))],
            ],
            dark=True,
        ),
        paragraph("How the cost is shared", "section"),
        meter(split["dulha"], plan.total_paise, split=True),
        panel(
            [
                [
                    paragraph(
                        family.title() + "  ·  " + side_label(family, names), "small"
                    ),
                    item(money(split[family]), ""),
                ]
                for family in SIDES
            ]
        ),
        paragraph(
            money(abs(plan.remaining_paise))
            + (" remaining" if plan.remaining_paise >= 0 else " over budget"),
            "small",
        ),
        paragraph("Cost breakdown", "section"),
        budget_table(entry),
        paragraph(
            "Confirm availability, taxes and final charges with vendors.", "small"
        ),
        *[
            item(line.category.title() + " source", source)
            for line in plan.costs
            for source in line.sources
        ],
        *[paragraph(reason, "small") for reason in plan.blockers],
        panel(
            [[paragraph("Round " + str(entry.number))], [paragraph(heading, "impact")]],
            dark=True,
        ),
    ]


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
    history = sorted(wedding_rounds or [], key=lambda entry: entry.number)
    latest = history[-1] if history else None
    other = "dulhan" if side == "dulha" else "dulha"
    title = (
        " & ".join(member_names[key] for key in SIDES)
        if all(key in member_names for key in SIDES)
        else "Wedding plan"
    )
    identity = [
        [
            paragraph("YOUR SIDE"),
            paragraph(side.title(), "impact"),
            paragraph(side_label(side, member_names)),
        ]
    ]
    if host_name:
        identity.append(
            [paragraph(f"INVITATION FROM {other.upper()}"), paragraph(host_name)]
        )
    story = [
        paragraph(title, "title"),
        paragraph(
            "WEDDING PLAN   /   " + (latest.proposal.city if latest else city),
            "subtitle",
        ),
        panel(identity, dark=True),
    ]
    if latest:
        story.append(paragraph("Your rounds", "section"))
        previous = None
        peak = max(entry.proposal.total_paise for entry in history)
        for entry in history:
            story.append(round_card(entry, previous, member_names, peak))
            previous = entry
        if not summary_only and submission:
            story.append(paragraph("Your original preferences", "section"))
            story.append(
                panel(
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
                            item("Functions", ", ".join(submission.functions).title()),
                            item(
                                "Required",
                                ", ".join(submission.required_functions).title()
                                or "None",
                            ),
                        ],
                    ]
                )
            )
            if submission.flexibility_notes:
                story.append(item("Notes", submission.flexibility_notes))
        story.extend(final_plan(latest, state, member_names))
        return render(story)
    if rounds:
        story.append(paragraph("Round summary", "section"))
        for entry in sorted(rounds, key=lambda entry: entry.round_number):
            story.append(item(f"Round {entry.round_number}", entry.mediator_note))
    story.append(paragraph(STATE_LABEL[state], "section"))
    if isinstance(outcome, Plan):
        story.extend(
            [
                paragraph(
                    "Venue rental estimate"
                    if outcome.cost_basis == "venue_rental"
                    else "Historical estimate",
                    "section",
                ),
                *plan_items(outcome, member_names),
            ]
        )
    elif isinstance(outcome, GapReport):
        story.extend(
            [
                paragraph("Negotiation outcome", "section"),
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
        story.append(paragraph("Published pricing", "section"))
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
        return render(story)
    story.append(paragraph("Your family’s submission", "section"))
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
        story.append(
            {
                "kind": "card",
                "children": [
                    paragraph(f"Round {round_.round_number}", "section"),
                    *plan_items(round_.proposal, member_names),
                ],
            }
        )
        for family, reaction in round_.side_reactions.items():
            decision = "Accepted" if reaction.accepted else "Raised concerns"
            story.append(
                item(side_label(family, member_names), f"{decision}. {reaction.reason}")
            )

    return render(story)
