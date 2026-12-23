from datetime import UTC, datetime

from backend.agents.schemas import VenueEstimate
from backend.submissions import SideSubmission, WeddingPreferences
from backend.vendor_pricing import CELEBRATION_PARK_LISTING
from backend.wedding_rounds import build_round, positions_for_round, RoundResponse


def family(side, city, venue, function, low, high, cap, **costs):
    return SideSubmission(
        side=side,
        budget_paise=cap,
        functions=[function],
        required_functions=[function],
        guest_count=high,
        minimum_guest_count=low,
        venue_preference=venue,
        flexibility_notes=None,
        submitted_at=datetime.now(UTC),
        wedding_preferences=WeddingPreferences(city=city, **costs),
    )


def test_full_cost_and_independent_family_preferences():
    first = family(
        "dulhan",
        "Bengaluru",
        "Celebration Park",
        "wedding",
        100,
        150,
        50_000_000,
        catering_per_guest_paise=80_000,
        decor_paise=5_000_000,
    )
    second = family(
        "dulha",
        "Mumbai",
        "Harbour Hall",
        "reception",
        120,
        180,
        60_000_000,
        venue_per_event_paise=8_000_000,
        tax_paise=1_000_000,
    )
    positions = {item.side: item for item in (first, second)}
    initial = build_round("Bengaluru", positions, {}, [])
    assert initial.number == 1
    assert set(initial.proposal.functions) == {"wedding", "reception"}
    assert initial.proposal.guests == 150
    assert initial.proposal.city == "Mumbai"
    assert initial.proposal.assessments["dulhan"].counter.city == "Bengaluru"
    assert initial.proposal.assessments["dulhan"].concerns == ["city", "venue"]
    cost = {line.category: line for line in initial.proposal.costs}
    assert set(cost) == {
        "venue",
        "tax",
        "catering",
        "decor",
        "photography",
        "transport",
    }
    assert cost["venue"].provenance == "entered"
    assert cost["venue"].amount_paise == 16_000_000
    assert cost["tax"].provenance == "entered"
    assert cost["catering"].quantity == 300
    assert cost["catering"].provenance == "estimated"
    total = sum(line.amount_paise for line in cost.values())
    assert (
        total
        == initial.proposal.total_paise
        == sum(initial.proposal.contributions_paise.values())
    )
    assert initial.proposal.remaining_paise == 110_000_000 - total
    assert (
        initial.proposal.contributions_paise["dulha"]
        != initial.proposal.contributions_paise["dulhan"]
    )
    assert initial.proposal.can_confirm
    initial.responses = {
        "dulhan": RoundResponse(action="revise"),
        "dulha": RoundResponse(action="confirm"),
    }
    updated = build_round(
        "Bengaluru", positions_for_round([first, second], [initial]), {}, [initial]
    )
    assert updated.number == 2
    assert updated.proposal.guests < initial.proposal.guests
    assert updated.proposal.total_paise < initial.proposal.total_paise
    assert updated.responses == {}


def test_hall_can_fit_while_full_budget_fails():
    sides = [
        family(side, "Bengaluru", "Celebration Park", "wedding", 200, 200, 20_000_000)
        for side in ("dulhan", "dulha")
    ]
    result = build_round(
        "Bengaluru",
        {side.side: side for side in sides},
        {
            "bengaluru": [
                VenueEstimate(
                    function="wedding",
                    venue_type="Celebration Park",
                    cost_basis="venue_rental",
                    source=CELEBRATION_PARK_LISTING,
                    estimated_cost_range_paise=(25_000_000, 25_000_000),
                    source_updated_at=datetime.now(UTC),
                ),
            ]
        },
        [],
    )
    assert result.proposal.costs[0].provenance == "quoted"
    assert (
        result.proposal.costs[0].amount_paise < 40_000_000 < result.proposal.total_paise
    )
    assert result.proposal.remaining_paise < 0
    assert not result.proposal.can_confirm


def test_pdf_lists_only_played_rounds_then_the_decision():
    import re
    from io import BytesIO
    from pypdf import PdfReader
    from backend.negotiation_pdf import wedding_pdf

    def extract(data):
        return " ".join(
            " ".join(
                page.extract_text() for page in PdfReader(BytesIO(data)).pages
            ).split()
        )

    bride = family(
        "dulhan",
        "Bengaluru",
        "Lantern Gardens",
        "wedding",
        80,
        150,
        40_000_000,
        venue_per_event_paise=6_000_000,
    )
    groom = family(
        "dulha",
        "Mumbai",
        "Harbour Hall",
        "reception",
        110,
        200,
        70_000_000,
        venue_per_event_paise=4_500_000,
    )
    names = {"dulha": "Arjun Rao", "dulhan": "Meera Shah"}
    history = []
    for count in range(1, 5):
        proposal = build_round(
            "Mumbai", positions_for_round([bride, groom], history), {}, history
        )
        proposal.responses = {side: RoundResponse(action="confirm") for side in names}
        history.append(proposal)
        for side, host in (("dulha", names["dulhan"]), ("dulhan", None)):
            data = wedding_pdf(
                "Mumbai",
                "ACCEPTED",
                side,
                groom if host else bride,
                [],
                None,
                host,
                names,
                summary_only=not host,
                wedding_rounds=history[::-1],
            )
            assert data.startswith(b"%PDF-")
            rendered = extract(data)
            assert "DOWNLOADED BY" not in rendered
            assert ("INVITATION FROM DULHAN" in rendered) == bool(host)
            assert side.title() in rendered and names[side] in rendered
            assert re.findall(r"Round (\d+)", rendered) == [
                str(i) for i in range(1, count + 1)
            ] + [str(count)]
            assert rendered.index("Both families accepted") > rendered.rindex("Round ")
            assert "Cost breakdown" in rendered and "Catering" in rendered
            assert ("Your original preferences" in rendered) == bool(host)
        proposal.responses["dulhan"] = RoundResponse(action="revise")

    for state, label in (
        ("FLAGGED_GAP", "No agreement"),
        ("NEGOTIATING", "Awaiting agreement"),
    ):
        if state == "NEGOTIATING":
            history[-1].responses.clear()
        data = wedding_pdf(
            "Mumbai",
            state,
            "dulhan",
            bride,
            [],
            None,
            member_names=names,
            wedding_rounds=history,
        )
        rendered = extract(data)
        assert label in rendered
        assert "Both families accepted" not in rendered


def test_pdf_treats_names_as_literal_text():
    from io import BytesIO
    from pypdf import PdfReader
    from backend.negotiation_pdf import wedding_pdf

    name = "Meera #pagebreak()"
    data = wedding_pdf(
        "Mumbai", "CREATED", "dulhan", None, [], None, member_names={"dulhan": name}
    )
    pages = PdfReader(BytesIO(data)).pages
    assert len(pages) == 1
    assert name in pages[0].extract_text()
