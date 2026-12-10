from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest

from backend.agents.mediator import mediate_round
from backend.agents.routing import OutOfScope
from backend.agents.schemas import (
    GapReport,
    MediatorNote,
    MediatorProposal,
    NegotiationRound,
    Plan,
    SidePosition,
    SideReaction,
    VenueEstimate,
)
from backend.submissions import SideSubmission
from backend.vendor_pricing import CELEBRATION_PARK_LISTING, KOLHAPUR_LISTING, KOLHAPUR_VENUE


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
@pytest.mark.parametrize(
    (
        "price_low",
        "guest_count",
        "budget_paise",
        "history_length",
        "state",
        "blocked_call",
    ),
    [
        (90_000, 80, 60_000, 0, "ACCEPTED", None),
        (90_000, 90, 60_000, 0, None, None),
        (90_000, 80, 40_000, 0, None, None),
        (110_000, 80, 60_000, 3, "FLAGGED_GAP", None),
        (90_000, 80, 60_000, 4, None, None),
        (90_000, 80, 60_000, 0, None, 1),
        (90_000, 80, 60_000, 1, "ACCEPTED", None),
        (110_000, 80, 60_000, 1, None, None),
    ],
)
async def test_round_checks_hard_limits_and_stops_at_four(
    price_low, guest_count, budget_paise, history_length, state, blocked_call
):
    now = datetime.now(UTC)
    venue_switch = history_length == 1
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
        venue_type="Terrace" if venue_switch else "Hall",
    )
    reaction = SideReaction(
        accepted=True, position=position, reason="We considered the proposal."
    )
    note = MediatorNote(note="Both sides considered the proposal.")
    gap = GapReport(
        conflicting_constraints=["venue"],
        explanation="Review available venue prices.",
    )
    router = AsyncMock()
    router.run.side_effect = [
        OutOfScope(["scope_guard"], "output")
        if blocked_call
        else MediatorProposal(plan=plan)
    ]
    history = [
        NegotiationRound(
            round_number=index,
            proposal=plan.model_copy(update={"venue_type": "Hall"}),
            side_reactions={"dulha": reaction, "dulhan": reaction},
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
    if venue_switch:
        grounding = [
            grounding[0].model_copy(
                update={"estimated_cost_range_paise": (90_000, 140_000)}
            ),
            grounding[0].model_copy(
                update={"venue_type": "Terrace", "cost_basis": "venue_rental"}
            ),
        ]
    if history_length == 4:
        with pytest.raises(ValueError, match="round limit"):
            await mediate_round(router, "Pune", submissions, grounding, history)
        router.run.assert_not_awaited()
        return
    if blocked_call is not None:
        with pytest.raises(OutOfScope) as error:
            await mediate_round(router, "Pune", submissions, grounding, history)
        assert error.value.boundary == "output"
        assert router.run.await_count == blocked_call
        return

    result = await mediate_round(router, "Pune", submissions, grounding, history)
    assert result.round_number == history_length + 1
    assert result.terminal_state == state
    assert [call.args[0] for call in router.run.await_args_list] == ["mediator"]
    expected_plan = plan
    if venue_switch:
        expected_plan = plan.model_copy(update={"cost_basis": "venue_rental"})
    assert (
        result.outcome
        == {"ACCEPTED": expected_plan, "FLAGGED_GAP": gap, None: None}[state]
    )
    if guest_count > position.guest_count or budget_paise < 50_000:
        assert all(not item.accepted for item in result.side_reactions.values())


@pytest.mark.anyio
@pytest.mark.parametrize(
    "dulha_budget,dulhan_budget,accepted",
    [
        (50_000_000, 50_000_000, (True, True)),
        (25_000_000, 30_000_000, (False, False)),
        (25_000_000, 50_000_000, (False, True)),
        (29_000_000, 29_000_000, (True, True)),
    ],
)
async def test_mumbai_budget_respects_both_caps(dulha_budget, dulhan_budget, accepted):
    now = datetime.now(UTC)
    functions = ["engagement", "sangeet", "wedding", "reception"]
    submissions = {
        side: SideSubmission(
            side=side,
            budget_paise=budget,
            minimum_guest_count=190,
            guest_count=210,
            functions=functions,
            required_functions=functions,
            venue_preference="Banquet hall",
            flexibility_notes=None,
            submitted_at=now,
        )
        for side, budget in (("dulha", dulha_budget), ("dulhan", dulhan_budget))
    }
    plan = Plan(
        allocations_paise=dict.fromkeys(functions, 14_500_000),
        total_paise=58_000_000,
        dulha_contribution_paise=50_000_000,
        dulhan_contribution_paise=8_000_000,
        venue_type="Banquet hall",
        guest_count=200,
    )
    router = AsyncMock()
    router.run.return_value = MediatorProposal(plan=plan)
    quotes = [
        VenueEstimate(
            function=event,
            venue_type="Banquet hall",
            cost_basis="venue_rental",
            estimated_cost_range_paise=(14_500_000, 14_500_000),
            source_updated_at=now,
        )
        for event in functions
    ]
    result = await mediate_round(router, "Mumbai", submissions, quotes, [])
    assert (
        result.proposal.dulha_contribution_paise
        == result.proposal.dulhan_contribution_paise
        == 29_000_000
    )
    assert (
        tuple(result.side_reactions[side].accepted for side in submissions) == accepted
    )
    assert (result.terminal_state == "ACCEPTED") is all(accepted)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "guest_count,expected", [(200, "ACCEPTED"), (159, None), (401, None)]
)
async def test_kolhapur_rental_for_all_functions_respects_seating(
    guest_count, expected
):
    now = datetime.now(UTC)
    events = ["engagement", "sangeet", "wedding", "reception"]
    submissions = {
        side: SideSubmission(
            side=side,
            budget_paise=6_000_000,
            minimum_guest_count=100,
            guest_count=450,
            functions=events,
            required_functions=events,
            venue_preference="Banquet hall",
            flexibility_notes=None,
            submitted_at=now,
        )
        for side in ("dulha", "dulhan")
    }
    plan = Plan(
        allocations_paise=dict.fromkeys(events, 3_000_000),
        total_paise=12_000_000,
        dulha_contribution_paise=6_000_000,
        dulhan_contribution_paise=6_000_000,
        venue_type=KOLHAPUR_VENUE,
        guest_count=guest_count,
        cost_basis="venue_rental",
    )
    quotes = [
        VenueEstimate(
            function=event,
            venue_type=KOLHAPUR_VENUE,
            source=KOLHAPUR_LISTING,
            source_updated_at=now,
            cost_basis="venue_rental",
            estimated_cost_range_paise=(3_000_000, 3_000_000),
        )
        for event in events
    ]
    router = AsyncMock()
    router.run.return_value = MediatorProposal(plan=plan)
    result = await mediate_round(router, "Kolhapur", submissions, quotes, [])
    assert result.terminal_state == expected


@pytest.mark.anyio
@pytest.mark.parametrize("guests,expected", [(200, "ACCEPTED"), (301, None)])
async def test_zyte_bengaluru_rental_can_be_used_for_a_seated_wedding(guests, expected):
    now = datetime.now(UTC)
    submissions = {
        side: SideSubmission(
            side=side,
            budget_paise=20_000_000,
            minimum_guest_count=200,
            guest_count=350,
            functions=["wedding"],
            required_functions=["wedding"],
            venue_preference="Celebration Park",
            flexibility_notes=None,
            submitted_at=now,
        )
        for side in ("dulha", "dulhan")
    }
    quote = VenueEstimate(
        function="wedding",
        venue_type="Celebration Park",
        source=CELEBRATION_PARK_LISTING,
        source_updated_at=now,
        cost_basis="venue_rental",
        estimated_cost_range_paise=(25_000_000, 25_000_000),
    )
    router = AsyncMock()
    router.run.return_value = MediatorProposal(
        plan=Plan(
            allocations_paise={"wedding": 25_000_000},
            total_paise=25_000_000,
            dulha_contribution_paise=12_500_000,
            dulhan_contribution_paise=12_500_000,
            venue_type="Celebration Park",
            guest_count=guests,
            cost_basis="venue_rental",
        )
    )
    outcome = await mediate_round(router, "Bengaluru", submissions, [quote], [])
    assert outcome.terminal_state == expected
