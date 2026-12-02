from typing import Annotated, Literal, Self

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints
from pydantic import model_validator

from backend.contracts import Side, WeddingFunction

MAX_PAISE = 2**53 - 1
Paise = Annotated[int, Field(ge=0, le=MAX_PAISE)]
BudgetPaise = Annotated[int, Field(gt=0, le=MAX_PAISE)]
GuestCount = Annotated[int, Field(gt=0, le=2**31 - 1)]
Venue = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=120, pattern=r"^[^\x00]+$"
    ),
]
Note = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, min_length=1, max_length=1000, pattern=r"^[^\x00]+$"
    ),
]
Constraint = Literal["budget", "functions", "guest_count", "venue"]
CostBasis = Literal["function_estimate", "venue_rental"]


class AgentOutput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", hide_input_in_errors=True)


class SidePosition(AgentOutput):
    budget_paise: BudgetPaise
    functions: Annotated[list[WeddingFunction], Field(min_length=1, max_length=4)]
    guest_count: GuestCount
    venue_preference: Venue
    flexibility_notes: Note | None

    @model_validator(mode="after")
    def unique_functions(self) -> Self:
        if len(set(self.functions)) != len(self.functions):
            raise ValueError("Functions must be unique.")
        return self


class SideReaction(AgentOutput):
    accepted: bool
    position: SidePosition
    reason: Note


class VendorEstimate(AgentOutput):
    function: WeddingFunction
    estimated_cost_range_paise: tuple[Paise, Paise]
    source_updated_at: AwareDatetime

    @model_validator(mode="after")
    def ordered_range(self) -> Self:
        low, high = self.estimated_cost_range_paise
        if low > high:
            raise ValueError("The lower estimate must be at most the upper estimate.")
        return self


class VenueEstimate(VendorEstimate):
    venue_type: Venue
    source: str | None = None
    expires_at: AwareDatetime | None = None
    cost_basis: CostBasis = "function_estimate"


class Plan(AgentOutput):
    allocations_paise: Annotated[
        dict[WeddingFunction, Paise], Field(min_length=1, max_length=4)
    ]
    dulha_contribution_paise: Paise
    dulhan_contribution_paise: Paise
    total_paise: BudgetPaise
    guest_count: GuestCount
    venue_type: Venue
    cost_basis: CostBasis = "function_estimate"

    @model_validator(mode="after")
    def balanced_costs(self) -> Self:
        if not (
            sum(self.allocations_paise.values())
            == self.total_paise
            == self.dulha_contribution_paise + self.dulhan_contribution_paise
        ):
            raise ValueError("Allocations and contributions must sum to the total.")
        return self


class MediatorProposal(AgentOutput):
    plan: Plan


class MediatorNote(AgentOutput):
    note: Note


class GapReport(AgentOutput):
    conflicting_constraints: Annotated[
        list[Constraint], Field(min_length=1, max_length=4)
    ]
    explanation: Note

    @model_validator(mode="after")
    def unique_constraints(self) -> Self:
        if len(set(self.conflicting_constraints)) != len(self.conflicting_constraints):
            raise ValueError("Conflicting constraints must be unique.")
        return self


class NegotiationRound(BaseModel):
    round_number: Annotated[int, Field(ge=1, le=5)]
    proposal: Plan
    side_reactions: dict[Side, SideReaction]
    mediator_note: Note

    @model_validator(mode="after")
    def both_sides_reacted(self) -> Self:
        if self.side_reactions.keys() != {"dulha", "dulhan"}:
            raise ValueError("A negotiation round requires both reactions.")
        return self
