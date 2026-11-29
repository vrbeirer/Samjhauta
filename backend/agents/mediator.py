from typing import Literal

from pydantic import BaseModel

from backend.agents.routing import LLMRouter
from backend.agents.schemas import (
    Constraint,
    GapReport,
    MediatorNote,
    MediatorProposal,
    Plan,
    SideReaction,
    VendorEstimate,
    Venue,
)
from backend.contracts import Side
from backend.submissions import SideSubmission

MAX_ROUNDS = 5


class VenueEstimate(VendorEstimate):
    venue_type: Venue


class NegotiationRound(BaseModel):
    round_number: int
    proposal: Plan
    side_reactions: dict[Side, SideReaction]
    mediator_note: str


class RoundCheckpoint(NegotiationRound):
    terminal_state: Literal["ACCEPTED", "FLAGGED_GAP"] | None = None
    outcome: Plan | GapReport | None = None


def side_conflicts(plan: Plan, submission: SideSubmission) -> list[Constraint]:
    contribution = (
        plan.dulha_contribution_paise
        if submission.side == "dulha"
        else plan.dulhan_contribution_paise
    )
    conflicts: list[Constraint] = []
    if contribution > submission.budget_paise:
        conflicts.append("budget")
    if not submission.minimum_guest_count <= plan.guest_count <= submission.guest_count:
        conflicts.append("guest_count")
    if not set(submission.required_functions) <= plan.allocations_paise.keys():
        conflicts.append("functions")
    return conflicts


def proposal_conflicts(
    plan: Plan, submissions: dict[Side, SideSubmission], grounding: list[VenueEstimate]
) -> list[Constraint]:
    conflicts = {
        item
        for submission in submissions.values()
        for item in side_conflicts(plan, submission)
    }
    requested = {
        item for submission in submissions.values() for item in submission.functions
    }
    if not plan.allocations_paise.keys() <= requested:
        conflicts.add("functions")
    venue_quotes = [quote for quote in grounding if quote.venue_type == plan.venue_type]
    if any(
        not any(
            quote.function == function
            and quote.estimated_cost_range_paise[0]
            <= allocation
            <= quote.estimated_cost_range_paise[1]
            for quote in venue_quotes
        )
        for function, allocation in plan.allocations_paise.items()
    ):
        conflicts.add("venue")
    return sorted(conflicts)


async def mediate_round(
    router: LLMRouter,
    city: str,
    submissions: dict[Side, SideSubmission],
    grounding: list[VenueEstimate],
    history: list[NegotiationRound],
) -> RoundCheckpoint:
    round_number = len(history) + 1
    if round_number > MAX_ROUNDS:
        raise ValueError("The negotiation round limit has been reached.")

    positions = {
        side: value.model_dump(mode="json", exclude={"submitted_at"})
        for side, value in submissions.items()
    }
    context = {
        "city": city,
        "round_number": round_number,
        "submissions": positions,
        "vendor_estimates": [quote.model_dump(mode="json") for quote in grounding],
        "past_rounds": [item.model_dump(mode="json") for item in history],
    }
    proposal = await router.run(
        "mediator",
        "Propose a feasible wedding logistics plan using only priced functions at one quoted venue type. "
        "Respect each side's stated contribution limit, guest range, and required functions. "
        "If their constraints conflict, propose the closest grounded plan for the sides to consider.",
        context,
        MediatorProposal,
    )
    plan = proposal.plan
    plan_data = plan.model_dump(mode="json")
    reactions: dict[Side, SideReaction] = {}
    for side, position in positions.items():
        reaction = await router.run(
            side,
            "Assess this exact proposal for your side. Accept only if it fits your submission. "
            "Explain any tradeoffs or conflicts in wedding logistics terms.",
            {"city": city, "submission": position, "proposal": plan_data},
            SideReaction,
        )
        violations = side_conflicts(plan, submissions[side])
        if violations:
            reason = ", ".join(item.replace("_", " ") for item in violations)
            reaction = reaction.model_copy(
                update={
                    "accepted": False,
                    "reason": f"The proposal exceeds the submitted limits for {reason}.",
                }
            )
        reactions[side] = reaction

    conflicts = proposal_conflicts(plan, submissions, grounding)
    accepted = not conflicts and all(
        reaction.accepted for reaction in reactions.values()
    )
    summary = {
        **context,
        "proposal": plan_data,
        "side_reactions": {
            side: reaction.model_dump(mode="json")
            for side, reaction in reactions.items()
        },
        "hard_conflicts": conflicts,
        "accepted": accepted,
    }
    note = await router.run(
        "mediator",
        "Summarize what changed and what remains unresolved. Use the supplied acceptance result.",
        summary,
        MediatorNote,
    )
    checkpoint = RoundCheckpoint(
        round_number=round_number,
        proposal=plan,
        side_reactions=reactions,
        mediator_note=note.note,
    )
    if accepted:
        checkpoint.terminal_state = "ACCEPTED"
        checkpoint.outcome = plan
    elif round_number == MAX_ROUNDS:
        checkpoint.terminal_state = "FLAGGED_GAP"
        checkpoint.outcome = await router.run(
            "mediator",
            "Explain the documented differences that prevented agreement. Use the submissions, "
            "known proposal conflicts, and side reactions as evidence. Do not invent constraints.",
            summary,
            GapReport,
        )
    return checkpoint
