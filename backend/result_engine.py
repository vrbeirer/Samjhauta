from collections import defaultdict
from itertools import combinations
from typing import Literal

from pydantic import BaseModel, Field

from backend.agents.schemas import MAX_PAISE, CostBasis, GapReport, Plan, VenueEstimate
from backend.contracts import Side, WeddingFunction
from backend.submissions import SideSubmission
from backend.vendor_pricing import (
    MUMBAI_LISTING,
    SEATED_GUEST_RANGES,
    fits_seated_capacity,
)


class ResultFacts(BaseModel):
    kind: Literal["fit", "conflict", "unpriced"]
    minimum_guests: int
    maximum_guests: int
    required_functions: list[WeddingFunction]
    pricing: Literal["verified", "incomplete", "not_checked"]
    quotes: list[VenueEstimate] = Field(default_factory=list)


class DecidedResult(BaseModel):
    outcome: Plan | GapReport
    facts: ResultFacts


def guest_interval(submissions: dict[Side, SideSubmission]) -> tuple[int, int]:
    return (
        max(item.minimum_guest_count for item in submissions.values()),
        min(item.guest_count for item in submissions.values()),
    )


def decide_result(
    submissions: dict[Side, SideSubmission], quotes: list[VenueEstimate]
) -> DecidedResult:
    minimum, maximum = guest_interval(submissions)
    required = {
        item for side in submissions.values() for item in side.required_functions
    }
    requested = {item for side in submissions.values() for item in side.functions}
    facts = ResultFacts(
        kind="conflict",
        minimum_guests=minimum,
        maximum_guests=maximum,
        required_functions=sorted(required),
        pricing="not_checked",
    )
    if minimum > maximum:
        return DecidedResult(
            outcome=GapReport(
                conflicting_constraints=["guest_count"],
                explanation="The guest ranges do not overlap.",
            ),
            facts=facts,
        )

    offers: dict[
        tuple[str, str | None, CostBasis], dict[WeddingFunction, VenueEstimate]
    ]
    offers = defaultdict(dict)
    for quote in quotes:
        if not fits_seated_capacity(quote.source, minimum, maximum):
            continue
        if (
            quote.cost_basis == "venue_rental"
            and quote.source not in SEATED_GUEST_RANGES
        ):
            continue
        key = (quote.venue_type, quote.source, quote.cost_basis)
        offers[key].setdefault(quote.function, quote)

    candidates: list[
        tuple[
            tuple[int, int, int, str, str, tuple[str, ...]], Plan, list[VenueEstimate]
        ]
    ] = []
    coverage = False
    for (venue, source, basis), available in offers.items():
        venue_name = "Panjiwadi" if source == MUMBAI_LISTING else venue
        venue_labels = {venue.casefold(), venue_name.casefold()}
        venue_matches = sum(
            side.venue_preference.casefold() in venue_labels
            for side in submissions.values()
        )
        eligible = sorted(requested.intersection(available))
        if not required.issubset(eligible):
            continue
        for count in range(max(1, len(required)), len(eligible) + 1):
            for functions in combinations(eligible, count):
                if not required.issubset(functions):
                    continue
                coverage = True
                selected = [available[item] for item in functions]
                amounts = {
                    quote.function: quote.estimated_cost_range_paise[1]
                    for quote in selected
                }
                total = sum(amounts.values())
                dulha = total // 2
                dulhan = total - dulha
                if (
                    not 0 < total <= MAX_PAISE
                    or dulha > submissions["dulha"].budget_paise
                    or dulhan > submissions["dulhan"].budget_paise
                ):
                    continue
                guests = min(
                    maximum, SEATED_GUEST_RANGES.get(source, (minimum, maximum))[1]
                )
                plan = Plan(
                    allocations_paise=amounts,
                    total_paise=total,
                    dulha_contribution_paise=dulha,
                    dulhan_contribution_paise=dulhan,
                    guest_count=guests,
                    venue_type=venue_name,
                    cost_basis=basis,
                )
                preferences = sum(
                    len(set(side.functions).intersection(functions))
                    for side in submissions.values()
                )
                candidates.append(
                    (
                        (
                            -preferences,
                            -venue_matches,
                            total,
                            venue_name,
                            source or "",
                            functions,
                        ),
                        plan,
                        selected,
                    )
                )

    if candidates:
        _, plan, selected = min(candidates, key=lambda candidate: candidate[0])
        facts.kind = "fit"
        facts.pricing = "verified"
        facts.quotes = selected
        return DecidedResult(outcome=plan, facts=facts)

    facts.kind = "conflict" if coverage else "unpriced"
    facts.pricing = "verified" if coverage else "incomplete"
    return DecidedResult(
        outcome=GapReport(
            conflicting_constraints=["budget"] if coverage else ["venue"],
            explanation=(
                "The verified options exceed at least one contribution limit with an equal split."
                if coverage
                else "Current venue prices do not cover the selected functions and guest range."
            ),
        ),
        facts=facts,
    )
