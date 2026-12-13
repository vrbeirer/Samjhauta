"""Grounded family agents and mediator for an immutable round of proposals."""

from collections import defaultdict
from itertools import combinations
from typing import Literal

from pydantic import BaseModel, Field

from backend.agents.schemas import VenueEstimate
from backend.contracts import Side, WeddingFunction
from backend.submissions import SideSubmission, SubmissionInput
from backend.vendor_pricing import MUMBAI_LISTING, SEATED_GUEST_RANGES

SIDES: tuple[Side, Side] = ("dulhan", "dulha")
MAX_WEDDING_ROUNDS = 4
# Planning assumptions in paise. The user can replace each with their own figure.
HALL_PER_FUNCTION = 250_000_00
MEAL_PER_GUEST = 1_000_00
DECOR_PER_FUNCTION = 50_000_00
PHOTO_TOTAL = 75_000_00
TRANSPORT_TOTAL = 30_000_00
TAX_RESERVE_PERCENT = 18


class CostLine(BaseModel):
    category: Literal["venue", "tax", "catering", "decor", "photography", "transport"]
    amount_paise: int
    provenance: Literal["quoted", "entered", "estimated"]
    explanation: str
    sources: list[str] = Field(default_factory=list)
    entered_by: Side | None = None
    unit_paise: int | None = None
    quantity: int | None = None


class FamilyCounter(BaseModel):
    city: str
    venue: str
    guests: int
    functions: list[WeddingFunction]
    share_paise: int


class FamilyAssessment(BaseModel):
    concerns: list[Literal["budget", "city", "venue", "guests", "functions"]]
    requested_city: str
    requested_venue: str
    guest_minimum: int
    guest_maximum: int
    required_functions: list[WeddingFunction]
    cap_paise: int
    counter: FamilyCounter | None = None


class WeddingProposal(BaseModel):
    city: str
    venue: str
    guests: int
    functions: list[WeddingFunction]
    costs: list[CostLine]
    total_paise: int
    remaining_paise: int
    contributions_paise: dict[Side, int]
    can_confirm: bool
    blockers: list[str]
    assessments: dict[Side, FamilyAssessment]


class RoundResponse(BaseModel):
    action: Literal["confirm", "revise"]
    revision: SubmissionInput | None = None


class WeddingRound(BaseModel):
    number: int = Field(ge=1, le=MAX_WEDDING_ROUNDS)
    proposal: WeddingProposal
    changes: list[str]
    responses: dict[Side, RoundResponse] = Field(default_factory=dict)


def city_for(position: SideSubmission, city: str) -> str:
    return position.wedding_preferences.city if position.wedding_preferences else city


def positions_for_round(
    initial: list[SideSubmission], history: list[WeddingRound]
) -> dict[Side, SideSubmission]:
    positions = {position.side: position for position in initial}
    for completed in history:
        for side, response in completed.responses.items():
            if response.revision:
                positions[side] = SideSubmission(
                    side=side,
                    submitted_at=positions[side].submitted_at,
                    **response.revision.model_dump(),
                )
    return positions


def entered(
    positions: dict[Side, SideSubmission],
    city: str,
    field: str,
    venue: str | None = None,
) -> tuple[int, Side] | None:
    amounts = [
        (value, position.side)
        for position in positions.values()
        if position.wedding_preferences
        and position.wedding_preferences.city.casefold() == city.casefold()
        and (venue is None or position.venue_preference.casefold() == venue.casefold())
        and (value := getattr(position.wedding_preferences, field)) is not None
    ]
    return max(amounts, default=None)


def budget_lines(
    positions: dict[Side, SideSubmission],
    city: str,
    venue: str,
    functions: tuple[WeddingFunction, ...],
    guests: int,
    quotes: dict[WeddingFunction, VenueEstimate],
) -> list[CostLine]:
    count = len(functions)
    matches = [quotes[f] for f in functions if f in quotes]
    venue_price = entered(positions, city, "venue_per_event_paise", venue)
    if len(matches) == count and (
        not venue_price
        or sum(q.estimated_cost_range_paise[1] for q in matches)
        >= venue_price[0] * count
    ):
        hall = CostLine(
            category="venue",
            amount_paise=sum(q.estimated_cost_range_paise[1] for q in matches),
            provenance="quoted",
            explanation="Published upper rates, with a separate booking per function.",
            sources=sorted({quote.source for quote in matches if quote.source}),
        )
    elif venue_price:
        hall = CostLine(
            category="venue",
            amount_paise=venue_price[0] * count,
            provenance="entered",
            explanation="Rate entered for this venue, with one booking per function.",
            entered_by=venue_price[1],
            unit_paise=venue_price[0],
            quantity=count,
        )
    else:
        hall = CostLine(
            category="venue",
            amount_paise=sum(q.estimated_cost_range_paise[1] for q in matches)
            + (count - len(matches)) * HALL_PER_FUNCTION,
            provenance="estimated",
            explanation="Published rates where available, with a planning allowance for each unquoted booking.",
            sources=sorted({quote.source for quote in matches if quote.source}),
        )

    lines = [hall]
    assumptions = (
        (
            "catering",
            "catering_per_guest_paise",
            MEAL_PER_GUEST,
            guests * count,
            "One meal per guest at each function.",
        ),
        (
            "decor",
            "decor_paise",
            DECOR_PER_FUNCTION * count,
            1,
            "Décor allowance across the proposed functions.",
        ),
        (
            "photography",
            "photography_paise",
            PHOTO_TOTAL,
            1,
            "Photography allowance for the full plan.",
        ),
        (
            "transport",
            "transport_paise",
            TRANSPORT_TOTAL,
            1,
            "Transport allowance for the full plan.",
        ),
    )
    for category, field, default, units, detail in assumptions:
        provided = entered(positions, city, field)
        unit = provided[0] if provided else default
        lines.append(
            CostLine(
                category=category,
                amount_paise=unit * units,
                provenance="entered" if provided else "estimated",
                explanation=detail,
                entered_by=provided[1] if provided else None,
                unit_paise=unit if category == "catering" else None,
                quantity=units if category == "catering" else None,
            )
        )
    tax = entered(positions, city, "tax_paise")
    subtotal = sum(line.amount_paise for line in lines)
    lines.insert(
        1,
        CostLine(
            category="tax",
            amount_paise=tax[0]
            if tax
            else (subtotal * TAX_RESERVE_PERCENT + 99) // 100,
            provenance="entered" if tax else "estimated",
            explanation="Tax amount supplied for this city."
            if tax
            else "18% planning reserve on the subtotal. Confirm actual taxes with vendors.",
            entered_by=tax[1] if tax else None,
        ),
    )
    return lines


def assess_family(
    position: SideSubmission,
    default_city: str,
    city: str,
    venue: str,
    guests: int,
    functions: tuple[WeddingFunction, ...],
    share: int,
) -> FamilyAssessment:
    requested_city = city_for(position, default_city)
    comparisons = (
        ("budget", share > position.budget_paise),
        ("city", requested_city.casefold() != city.casefold()),
        ("venue", position.venue_preference.casefold() != venue.casefold()),
        ("guests", not position.minimum_guest_count <= guests <= position.guest_count),
        ("functions", not set(position.required_functions).issubset(functions)),
    )
    return FamilyAssessment(
        concerns=[name for name, mismatch in comparisons if mismatch],
        requested_city=requested_city,
        requested_venue=position.venue_preference,
        guest_minimum=position.minimum_guest_count,
        guest_maximum=position.guest_count,
        required_functions=position.required_functions,
        cap_paise=position.budget_paise,
    )


def build_round(
    default_city: str,
    positions: dict[Side, SideSubmission],
    city_quotes: dict[str, list[VenueEstimate]],
    history: list[WeddingRound],
) -> WeddingRound:
    required = {f for p in positions.values() for f in p.required_functions}
    requested = sorted({f for p in positions.values() for f in p.functions})
    options = [
        group
        for count in range(1, len(requested) + 1)
        for group in combinations(requested, count)
        if required.issubset(group)
    ]
    minimum = max(p.minimum_guest_count for p in positions.values())
    maximum = min(p.guest_count for p in positions.values())
    guests_options = {minimum, maximum, (minimum + maximum) // 2}
    caps = sum(p.budget_paise for p in positions.values())
    cities = {
        city_for(p, default_city).casefold(): city_for(p, default_city)
        for p in positions.values()
    }
    candidates: list[WeddingProposal] = []
    for city_key, city in cities.items():
        offers: dict[tuple[str, str], dict[WeddingFunction, VenueEstimate]] = (
            defaultdict(dict)
        )
        for q in city_quotes.get(city_key, []):
            if q.source and q.cost_basis == "venue_rental":
                venue = "Panjiwadi" if q.source == MUMBAI_LISTING else q.venue_type
                offers[(venue, q.source)].setdefault(q.function, q)
        existing = {venue.casefold() for venue, _ in offers}
        for p in positions.values():
            if (
                city_for(p, default_city).casefold() == city_key
                and p.venue_preference.casefold() not in existing
            ):
                offers[(p.venue_preference, "")] = {}
        for (venue, source), quotes in offers.items():
            for functions in options:
                for guests in sorted(guests_options):
                    lines = budget_lines(
                        positions, city, venue, functions, guests, quotes
                    )
                    total = sum(line.amount_paise for line in lines)
                    dulha = total * positions["dulha"].budget_paise // caps
                    shares = {"dulha": dulha, "dulhan": total - dulha}
                    assessments = {
                        side: assess_family(
                            position,
                            default_city,
                            city,
                            venue,
                            guests,
                            functions,
                            shares[side],
                        )
                        for side, position in positions.items()
                    }
                    blockers = []
                    if total > caps:
                        blockers.append(
                            "Full wedding costs exceed the combined contribution limits."
                        )
                    if any(
                        "guests" in value.concerns for value in assessments.values()
                    ):
                        blockers.append(
                            "The proposed guest count is outside one or both families’ limits."
                        )
                    capacity = SEATED_GUEST_RANGES.get(source)
                    if capacity and not capacity[0] <= guests <= capacity[1]:
                        blockers.append(
                            "The guest count is outside the venue’s published seating range."
                        )
                    candidates.append(
                        WeddingProposal(
                            city=city,
                            venue=venue,
                            guests=guests,
                            functions=list(functions),
                            costs=lines,
                            total_paise=total,
                            remaining_paise=caps - total,
                            contributions_paise=shares,
                            can_confirm=not blockers,
                            blockers=blockers,
                            assessments=assessments,
                        )
                    )

    def identity(plan: WeddingProposal):
        return (
            plan.city,
            plan.venue,
            plan.guests,
            tuple(plan.functions),
            plan.total_paise,
            plan.contributions_paise["dulha"],
            plan.contributions_paise["dulhan"],
        )

    previous = history[-1].proposal if history else None
    used = {identity(item.proposal) for item in history}

    def rank(plan: WeddingProposal):
        preferences = sum(
            len(set(p.functions).intersection(plan.functions))
            for p in positions.values()
        )
        differences = sum(len(item.concerns) for item in plan.assessments.values())
        return (
            identity(plan) in used,
            not plan.can_confirm,
            len(plan.blockers),
            -preferences if not previous else plan.total_paise,
            differences,
            -plan.guests,
            plan.total_paise,
            plan.city,
            plan.venue,
            tuple(plan.functions),
        )

    proposal = min(candidates, key=rank)
    for side, assessment in proposal.assessments.items():
        if not assessment.concerns:
            continue

        def family_rank(option: WeddingProposal):
            concerns = option.assessments[side].concerns
            return (
                sum(item in concerns for item in ("budget", "guests", "functions")),
                len(concerns),
                not option.can_confirm,
                option.contributions_paise[side],
                -option.guests,
                option.city,
                option.venue,
            )

        counter = min(candidates, key=family_rank)
        if identity(counter) != identity(proposal) and family_rank(
            counter
        ) < family_rank(proposal):
            assessment.counter = FamilyCounter(
                city=counter.city,
                venue=counter.venue,
                guests=counter.guests,
                functions=counter.functions,
                share_paise=counter.contributions_paise[side],
            )
    changes = ["Initial proposal based on both families’ submissions."]
    if previous:
        changes = []
        for label, before, after in (
            ("City", previous.city, proposal.city),
            ("Venue", previous.venue, proposal.venue),
            ("Guest count", previous.guests, proposal.guests),
            ("Functions", previous.functions, proposal.functions),
            ("Full budget", previous.total_paise, proposal.total_paise),
            (
                "Family contributions",
                previous.contributions_paise,
                proposal.contributions_paise,
            ),
        ):
            if before != after:
                if label in {"City", "Venue", "Guest count"}:
                    changes.append(f"{label} changed from {before} to {after}.")
                elif label == "Functions":
                    changes.append(
                        f"The proposal now includes {', '.join(proposal.functions)}."
                    )
                else:
                    changes.append(f"{label} changed from the previous round.")
        if not changes:
            changes.append(
                "The current limits and prices yielded the same option. Revise a limit to open up more options."
            )
    return WeddingRound(number=len(history) + 1, proposal=proposal, changes=changes)
