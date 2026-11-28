import json

import pytest
from pydantic import ValidationError

from backend.agents.schemas import (
    GapReport,
    MediatorProposal,
    SideReaction,
    VendorEstimate,
)


@pytest.fixture
def reaction():
    return {
        "accepted": True,
        "position": {
            "budget_paise": 500_000,
            "functions": ["wedding"],
            "guest_count": 80,
            "venue_preference": "Community hall",
            "flexibility_notes": None,
        },
        "reason": "The proposal fits our stated limits.",
    }


@pytest.mark.parametrize("budget", [500_000.0, "500000", True, 0, 2**53])
def test_side_positions_require_positive_safe_integer_paise(reaction, budget):
    assert SideReaction.model_validate(reaction).accepted is True
    reaction["position"]["budget_paise"] = budget
    with pytest.raises(ValidationError):
        SideReaction.model_validate(reaction)


@pytest.mark.parametrize("functions", [[], ["wedding", "wedding"], ["brunch"]])
def test_side_functions_are_valid_and_unique(reaction, functions):
    reaction["position"]["functions"] = functions
    with pytest.raises(ValidationError):
        SideReaction.model_validate(reaction)


def test_side_reaction_requires_boolean_and_rejects_extra_fields(reaction):
    reaction["accepted"] = "true"
    reaction["extra"] = "unexpected"
    with pytest.raises(ValidationError) as error:
        SideReaction.model_validate(reaction)
    assert {item["type"] for item in error.value.errors()} == {
        "bool_type",
        "extra_forbidden",
    }


@pytest.mark.parametrize(
    ("price_range", "updated_at"),
    [
        ([20, 10], "2026-11-28T00:00:00Z"),
        ([10, 20], "2026-11-28T00:00:00"),
        ([-10, 20], "2026-11-28T00:00:00Z"),
    ],
)
def test_vendor_range_is_ordered_nonnegative_and_dated(price_range, updated_at):
    payload = {
        "function": "wedding",
        "estimated_cost_range_paise": [10, 20],
        "source_updated_at": "2026-11-28T00:00:00Z",
    }
    assert VendorEstimate.model_validate_json(
        json.dumps(payload)
    ).estimated_cost_range_paise == (10, 20)
    payload.update(estimated_cost_range_paise=price_range, source_updated_at=updated_at)
    with pytest.raises(ValidationError):
        VendorEstimate.model_validate_json(json.dumps(payload))


@pytest.mark.parametrize("field", ["total_paise", "dulha_contribution_paise"])
def test_mediator_proposal_checks_allocation_and_contribution_totals(field):
    plan = {
        "allocations_paise": {"wedding": 100_000, "reception": 40_000},
        "dulha_contribution_paise": 70_000,
        "dulhan_contribution_paise": 70_000,
        "total_paise": 140_000,
        "guest_count": 80,
        "venue_type": "Community hall",
    }
    assert MediatorProposal.model_validate({"plan": plan}).plan.total_paise == 140_000
    plan[field] += 1
    with pytest.raises(ValidationError, match="must sum to the total"):
        MediatorProposal.model_validate({"plan": plan})


def test_gap_report_requires_specific_constraints_and_an_explanation():
    gap = {
        "conflicting_constraints": ["budget"],
        "explanation": "The minimum estimate exceeds both contributions.",
    }
    assert GapReport.model_validate(gap).conflicting_constraints == ["budget"]
    with pytest.raises(ValidationError):
        GapReport.model_validate(
            {**gap, "conflicting_constraints": ["budget", "budget"]}
        )
    with pytest.raises(ValidationError):
        GapReport.model_validate({**gap, "explanation": " "})
