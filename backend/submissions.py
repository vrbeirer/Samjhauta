from datetime import datetime
from typing import Annotated, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from backend.agents.schemas import BudgetPaise, GuestCount
from backend.contracts import Side, WeddingFunction
from backend.vendor_pricing import PricingLookup

EnteredCost = Annotated[int, Field(ge=0, le=1_000_000_000_000)]
MealCost = Annotated[int, Field(ge=1, le=100_000_000)]


class WeddingPreferences(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    city: str = Field(min_length=1, max_length=120)
    venue_per_event_paise: EnteredCost | None = None
    tax_paise: EnteredCost | None = None
    catering_per_guest_paise: MealCost | None = None
    decor_paise: EnteredCost | None = None
    photography_paise: EnteredCost | None = None
    transport_paise: EnteredCost | None = None

    @field_validator("city")
    @classmethod
    def validate_city(cls, value: str) -> str:
        return PricingLookup.valid_city(value)


class SubmissionInput(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    budget_paise: BudgetPaise
    functions: Annotated[list[WeddingFunction], Field(min_length=1, max_length=4)]
    required_functions: Annotated[list[WeddingFunction], Field(max_length=4)]
    guest_count: GuestCount
    minimum_guest_count: GuestCount
    venue_preference: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)
    ]
    flexibility_notes: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] | None
    ) = None
    wedding_preferences: WeddingPreferences | None = None

    @model_validator(mode="after")
    def validate_limits(self) -> Self:
        selected, required = set(self.functions), set(self.required_functions)
        if len(selected) != len(self.functions) or len(required) != len(
            self.required_functions
        ):
            raise ValueError("Functions must be unique.")
        if not required <= selected:
            raise ValueError("Required functions must be selected.")
        if self.minimum_guest_count > self.guest_count:
            raise ValueError("Minimum guest count cannot exceed the requested count.")
        if self.wedding_preferences and (
            self.guest_count > 100_000 or self.budget_paise > (2**53 - 1) // 2
        ):
            raise ValueError(
                "Enter at most 100,000 guests and a supported contribution."
            )
        if "\x00" in self.venue_preference or "\x00" in (self.flexibility_notes or ""):
            raise ValueError("Remove unsupported characters from the submission.")
        return self


class SideSubmission(BaseModel):
    side: Side
    budget_paise: int
    functions: list[WeddingFunction]
    required_functions: list[WeddingFunction]
    guest_count: int
    minimum_guest_count: int
    venue_preference: str
    flexibility_notes: str | None
    submitted_at: datetime
    wedding_preferences: WeddingPreferences | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
