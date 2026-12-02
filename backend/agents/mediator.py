import os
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
    VenueEstimate,
)
from backend.contracts import Side
from backend.submissions import SideSubmission

# Disable telemetry before CrewAI creates its event listeners.
os.environ["CREWAI_DISABLE_TELEMETRY"] = "true"
from crewai.flow.flow import Flow, listen, start  # noqa: E402

MAX_ROUNDS = 5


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
    plan: Plan,
    submissions: dict[Side, SideSubmission],
    venue_quotes: list[VenueEstimate],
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
    if any(
        not any(
            quote.function == function
            and quote.cost_basis == plan.cost_basis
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

    flow = NegotiationRoundFlow(router, city, submissions, grounding, history)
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
    ) -> None:
        super().__init__(tracing=False, suppress_flow_events=True, checkpoint=False)
        self.router = router
        self.city = city
        self.submissions = submissions
        self.grounding = grounding
        self.round_number = len(history) + 1
        self.positions = {
            side: value.model_dump(mode="json", exclude={"submitted_at"})
            for side, value in submissions.items()
        }
        self.context = {
            "city": city,
            "round_number": self.round_number,
            "submissions": self.positions,
            "vendor_estimates": [quote.model_dump(mode="json") for quote in grounding],
            "past_rounds": [item.model_dump(mode="json") for item in history],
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
            "Respect each side's stated contribution limit, guest range, and required functions. "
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

    @listen(propose)
    async def collect_reactions(self) -> None:
        plan_data = self.plan.model_dump(mode="json")
        for side, position in self.positions.items():
            reaction = await self.router.run(
                side,
                "Assess this exact proposal for your side. Accept only if it fits your submission. "
                "Explain any tradeoffs or conflicts in wedding logistics terms.",
                {
                    "city": self.city,
                    "round_number": self.round_number,
                    "submission": position,
                    "proposal": plan_data,
                    "vendor_estimates": [
                        quote.model_dump(mode="json") for quote in self.venue_quotes
                    ],
                },
                SideReaction,
            )
            violations = side_conflicts(self.plan, self.submissions[side])
            if violations:
                reason = ", ".join(item.replace("_", " ") for item in violations)
                reaction = reaction.model_copy(
                    update={
                        "accepted": False,
                        "reason": f"The proposal exceeds the submitted limits for {reason}.",
                    }
                )
            self.reactions[side] = reaction

    @listen(collect_reactions)
    async def finalize(self) -> None:
        conflicts = proposal_conflicts(self.plan, self.submissions, self.venue_quotes)
        accepted = not conflicts and all(
            reaction.accepted for reaction in self.reactions.values()
        )
        summary = {
            **self.context,
            "proposal": self.plan.model_dump(mode="json"),
            "side_reactions": {
                side: reaction.model_dump(mode="json")
                for side, reaction in self.reactions.items()
            },
            "hard_conflicts": conflicts,
            "accepted": accepted,
        }
        note = await self.router.run(
            "mediator",
            "Summarize what changed and what remains unresolved. Use the supplied acceptance result.",
            summary,
            MediatorNote,
        )
        checkpoint = RoundCheckpoint(
            round_number=self.round_number,
            proposal=self.plan,
            side_reactions=self.reactions,
            mediator_note=note.note,
        )
        if accepted:
            checkpoint.terminal_state = "ACCEPTED"
            checkpoint.outcome = self.plan
        elif self.round_number == MAX_ROUNDS:
            checkpoint.terminal_state = "FLAGGED_GAP"
            checkpoint.outcome = await self.router.run(
                "mediator",
                "Explain the documented differences that prevented agreement. Use the submissions, "
                "known proposal conflicts, and side reactions as evidence. Do not invent constraints.",
                summary,
                GapReport,
            )
        self.completed = checkpoint
