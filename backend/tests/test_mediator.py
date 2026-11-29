from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from backend.agents.mediator import NegotiationRound, VenueEstimate, mediate_round
from backend.agents.schemas import (
    GapReport,
    MediatorNote,
    MediatorProposal,
    Plan,
    SidePosition,
    SideReaction,
)
from backend.submissions import SideSubmission


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("price_low", "guest_count", "budget_paise", "history_length", "state"),
    [
        (90_000, 80, 60_000, 0, "ACCEPTED"),
        (90_000, 90, 60_000, 0, None),
        (90_000, 80, 40_000, 0, None),
        (110_000, 80, 60_000, 4, "FLAGGED_GAP"),
        (90_000, 80, 60_000, 5, None),
    ],
)
async def test_round_checks_hard_limits_and_stops_at_five(
    price_low, guest_count, budget_paise, history_length, state
):
    now = datetime.now(UTC)
    position = SidePosition(
        budget_paise=budget_paise,
        functions=["wedding"],
        guest_count=85,
        venue_preference="Hall",
        flexibility_notes=None,
    )
    submissions = {
        side: SideSubmission(
            **position.model_dump(),
            side=side,
            minimum_guest_count=70,
            required_functions=["wedding"],
            submitted_at=now,
        )
        for side in ("dulha", "dulhan")
    }
    plan = Plan(
        allocations_paise={"wedding": 100_000},
        total_paise=100_000,
        dulha_contribution_paise=50_000,
        dulhan_contribution_paise=50_000,
        guest_count=guest_count,
        venue_type="Hall",
    )
    reaction = SideReaction(
        accepted=True, position=position, reason="We considered the proposal."
    )
    note = MediatorNote(note="Both sides considered the proposal.")
    gap = GapReport(
        conflicting_constraints=["venue"],
        explanation="The quote exceeds the plan allocation.",
    )
    router = AsyncMock()
    router.run.side_effect = [
        MediatorProposal(plan=plan),
        reaction,
        reaction,
        note,
        gap,
    ]
    history = [
        NegotiationRound(
            round_number=index,
            proposal=plan,
            side_reactions={},
            mediator_note=note.note,
        )
        for index in range(1, history_length + 1)
    ]
    grounding = [
        VenueEstimate(
            function="wedding",
            venue_type="Hall",
            estimated_cost_range_paise=(price_low, 140_000),
            source_updated_at=now,
        )
    ]
    if history_length == 5:
        with pytest.raises(ValueError, match="round limit"):
            await mediate_round(router, "Pune", submissions, grounding, history)
        router.run.assert_not_awaited()
        return

    result = await mediate_round(router, "Pune", submissions, grounding, history)
    assert result.round_number == history_length + 1
    assert result.terminal_state == state
    assert result.outcome == {"ACCEPTED": plan, "FLAGGED_GAP": gap, None: None}[state]
    if guest_count > position.guest_count or budget_paise < 50_000:
        assert all(not item.accepted for item in result.side_reactions.values())
