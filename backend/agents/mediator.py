import os
from typing import Literal

from backend.agents.routing import LLMRouter
from backend.agents.schemas import (
    Constraint,
    GapReport,
    MediatorProposal,
    NegotiationRound,
    Plan,
    SideReaction,
    SidePosition,
    VenueEstimate,
)
from backend.contracts import Side
from backend.submissions import SideSubmission
from backend.vendor_pricing import KOLHAPUR_GUEST_RANGE, KOLHAPUR_LISTING

# Disable telemetry before CrewAI creates its event listeners.
os.environ["CREWAI_DISABLE_TELEMETRY"] = "true"
from crewai.flow.flow import Flow, listen, start  # noqa: E402

MAX_ROUNDS = 4

CONSTRAINT_LABELS = {
    "budget": "contribution limits",
    "guest_count": "guest counts",
    "functions": "required functions",
    "venue": "available venue prices",
}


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
    plan: Plan,
    submissions: dict[Side, SideSubmission],
    venue_quotes: list[VenueEstimate],
) -> list[Constraint]:
    conflicts = {
        item
        for submission in submissions.values()
        for item in side_conflicts(plan, submission)
    }
    if plan.total_paise > sum(side.budget_paise for side in submissions.values()):
        conflicts.add("budget")
    requested = {
        item for submission in submissions.values() for item in submission.functions
    }
    if not plan.allocations_paise.keys() <= requested:
        conflicts.add("functions")
    if any(
        not any(
            quote.function == function
            and quote.cost_basis == plan.cost_basis
            and (
                quote.source != KOLHAPUR_LISTING
                or KOLHAPUR_GUEST_RANGE[0]
                <= plan.guest_count
                <= KOLHAPUR_GUEST_RANGE[1]
            )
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
    round_limit: int = MAX_ROUNDS,
) -> RoundCheckpoint:
    round_number = len(history) + 1
    if round_number > round_limit:
        raise ValueError("The negotiation round limit has been reached.")

    flow = NegotiationRoundFlow(
        router, city, submissions, grounding, history, round_limit
    )
    await flow.kickoff_async()
    return flow.completed


class NegotiationRoundFlow(Flow):
    def __init__(
        self,
        router: LLMRouter,
        city: str,
        submissions: dict[Side, SideSubmission],
        grounding: list[VenueEstimate],
        history: list[NegotiationRound],
        round_limit: int,
    ) -> None:
        super().__init__(tracing=False, suppress_flow_events=True, checkpoint=False)
        self.router = router
        self.city = city
        self.submissions = submissions
        self.grounding = grounding
        self.round_number = len(history) + 1
        self.round_limit = round_limit
        self.positions = {
            side: value.model_dump(mode="json", exclude={"submitted_at"})
            for side, value in submissions.items()
        }
        self.context = {
            "city": city,
            "round_number": self.round_number,
            "submissions": self.positions,
            "vendor_estimates": [
                {
                    **quote.model_dump(mode="json"),
                    "allowed_guest_range": list(KOLHAPUR_GUEST_RANGE),
                }
                if quote.source == KOLHAPUR_LISTING
                else quote.model_dump(mode="json")
                for quote in grounding
            ],
            "past_rounds": [
                {
                    "round_number": item.round_number,
                    "plan": item.proposal.model_dump(mode="json"),
                    "remaining_issue": item.mediator_note,
                }
                for item in history
            ],
        }
        self.reactions: dict[Side, SideReaction] = {}
        self.plan: Plan
        self.completed: RoundCheckpoint

    @start()
    async def propose(self) -> None:
        proposal = await self.router.run(
            "mediator",
            "Propose a feasible wedding logistics plan using only priced functions at one quoted venue type. "
            "Use one cost basis. Venue rental prices cover published hall rent only. "
            "Each budget is that family's total contribution cap across all functions. "
            "Total cost must fit the sum of both caps, and each share must fit its own cap. "
            "Split shared costs equally. Respect both families’ guest ranges, any allowed_guest_range on the venue, and the required functions. "
            "If their constraints conflict, propose the closest grounded plan for the sides to consider.",
            self.context,
            MediatorProposal,
        )
        self.venue_quotes = [
            quote
            for quote in self.grounding
            if quote.venue_type == proposal.plan.venue_type
            and quote.function in proposal.plan.allocations_paise
        ]
        bases = {quote.cost_basis for quote in self.venue_quotes}
        self.plan = proposal.plan
        if len(bases) == 1:
            self.plan = self.plan.model_copy(update={"cost_basis": bases.pop()})
        # All currently supported line items are shared. Assign an odd paise deterministically.
        half = self.plan.total_paise // 2
        self.plan = self.plan.model_copy(
            update={
                "dulha_contribution_paise": half,
                "dulhan_contribution_paise": self.plan.total_paise - half,
            }
        )

    @listen(propose)
    async def collect_reactions(self) -> None:
        combined_budget = sum(item.budget_paise for item in self.submissions.values())
        for side, position in self.positions.items():
            violations = side_conflicts(self.plan, self.submissions[side])
            if self.plan.total_paise > combined_budget and "budget" not in violations:
                violations.append("budget")
            self.reactions[side] = SideReaction(
                accepted=not violations,
                position=SidePosition(
                    **{key: position[key] for key in SidePosition.model_fields}
                ),
                reason=(
                    f"Review {', '.join(CONSTRAINT_LABELS[item] for item in violations)}."
                    if violations
                    else "Fits this family’s submitted limits."
                ),
            )

    @listen(collect_reactions)
    async def finalize(self) -> None:
        conflicts = proposal_conflicts(self.plan, self.submissions, self.venue_quotes)
        accepted = not conflicts and all(
            reaction.accepted for reaction in self.reactions.values()
        )
        issue = (
            f"Review {', '.join(CONSTRAINT_LABELS[item] for item in conflicts)}."
            if conflicts
            else "Fits both families’ submitted limits."
        )
        if conflicts == ["guest_count"] and max(
            item.minimum_guest_count for item in self.submissions.values()
        ) > min(item.guest_count for item in self.submissions.values()):
            issue = "The guest ranges do not overlap."
        checkpoint = RoundCheckpoint(
            round_number=self.round_number,
            proposal=self.plan,
            side_reactions=self.reactions,
            mediator_note=issue,
        )
        if accepted:
            checkpoint.terminal_state = "ACCEPTED"
            checkpoint.outcome = self.plan
        elif self.round_number == self.round_limit:
            checkpoint.terminal_state = "FLAGGED_GAP"
            checkpoint.outcome = GapReport(
                conflicting_constraints=conflicts, explanation=issue
            )
        self.completed = checkpoint
