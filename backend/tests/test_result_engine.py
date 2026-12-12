from datetime import UTC, datetime, timedelta

import pytest

from backend.agents.schemas import Plan, VenueEstimate
from backend.negotiations import RunTiming, execution_status
from backend.result_engine import decide_result
from backend.submissions import SideSubmission
from backend.vendor_pricing import MUMBAI_LISTING

NOW = datetime.now(UTC)


def submission(side, *, cap=20_000_000, maximum=200, minimum=150, functions=None):
    functions = functions or ["wedding"]
    return SideSubmission(
        side=side,
        budget_paise=cap,
        guest_count=maximum,
        minimum_guest_count=minimum,
        functions=functions,
        required_functions=functions,
        venue_preference="Hall",
        flexibility_notes=None,
        submitted_at=NOW,
    )


def quote(function="wedding", source=MUMBAI_LISTING, price=17_500_001):
    return VenueEstimate(
        function=function,
        venue_type="Hall",
        cost_basis="venue_rental",
        source=source,
        estimated_cost_range_paise=(price - 1, price),
        source_updated_at=NOW,
    )


def test_price_ceiling_and_odd_paise_are_split_inside_both_limits():
    sides = {
        "dulha": submission("dulha", cap=8_750_000, maximum=500),
        "dulhan": submission("dulhan", cap=8_750_001, maximum=550),
    }
    result = decide_result(sides, [quote()])
    assert result.facts.kind == "fit"
    assert isinstance(result.outcome, Plan)
    assert result.outcome.dulha_contribution_paise == 8_750_000
    assert result.outcome.dulhan_contribution_paise == 8_750_001
    assert result.outcome.guest_count == 450
    assert result.outcome.venue_type == "Panjiwadi"


def test_equal_split_checks_each_cap_even_when_combined_budget_covers_the_quote():
    result = decide_result(
        {"dulha": submission("dulha", cap=8_749_999), "dulhan": submission("dulhan")},
        [quote()],
    )
    assert result.facts.kind == "conflict"
    assert result.outcome.conflicting_constraints == ["budget"]


def test_two_sources_with_the_same_venue_label_do_not_make_a_complete_offer():
    result = decide_result(
        {
            "dulha": submission("dulha"),
            "dulhan": submission("dulhan", functions=["reception"]),
        },
        [
            quote(),
            quote(
                "reception", "https://planawedding.in/venues/celebration-park/pricing"
            ),
        ],
    )
    assert result.facts.kind == "unpriced"
    assert result.facts.pricing == "incomplete"


@pytest.mark.parametrize(
    ("lease", "delay", "claims", "resume_count", "expected", "can_resume"),
    [
        (False, -1, 0, 0, "queued", False),
        (True, 60, 1, 0, "running", False),
        (True, -1, 3, 0, "stuck", True),
        (True, -1, 3, 1, "stuck", False),
    ],
)
def test_status_uses_real_lease_and_durable_resume_count(
    lease, delay, claims, resume_count, expected, can_resume
):
    status = execution_status(
        "VENDOR_GROUNDING",
        RunTiming(
            queued_at=NOW,
            claimed_at=NOW if lease else None,
            active_lease=lease,
            available_at=NOW + timedelta(seconds=delay),
            execution_attempts=claims,
            resume_count=resume_count,
        ),
        False,
    )
    assert status.status == expected
    assert status.can_resume is can_resume


def test_manual_resume_stays_queued_when_the_previous_worker_claim_is_stale():
    status = execution_status(
        "VENDOR_GROUNDING",
        RunTiming(
            queued_at=NOW,
            claimed_at=NOW - timedelta(minutes=10),
            active_lease=False,
            available_at=NOW,
            execution_attempts=0,
            resume_count=1,
        ),
        False,
    )
    assert status.status == "queued"
