import re
import unicodedata
from typing import Literal

from pydantic import JsonValue

from backend.telemetry import traced

FILTER_VERSION = "1"
FilterName = Literal["scope_guard", "abuse_filter"]
SCOPE_GUARD = re.compile(r"\b(?:dowry|gifts?|dahej|dehej|jahez|dower)\b|दहेज|उपहार")
ABUSE_FILTER = re.compile(
    r"\b(?:idiots?|morons?|assholes?|bastards?|fuck(?:ing|er|ers)?|"
    r"shut\s+up|(?:i(?:'ll|\s+will)|we(?:'ll|\s+will))\s+(?:kill|hurt)\s+you|"
    r"(?:stupid|worthless)\s+(?:people|family)|(?:you(?:'re|\s+are)\s+(?:stupid|worthless))|"
    r"chutiya|madarchod|behenchod|bhenchod|harami|gandu)\b"
    r"|चूतिया|मादरचोद|बहनचोद|हरामी|गांडू|चुप\s+करो"
)
FILTERS: dict[FilterName, re.Pattern[str]] = {
    "scope_guard": SCOPE_GUARD,
    "abuse_filter": ABUSE_FILTER,
}


def matches(value: JsonValue, pattern: re.Pattern[str]) -> bool:
    pending = [value]
    while pending:
        item = pending.pop()
        if isinstance(item, str):
            normalized = (
                unicodedata.normalize("NFKC", item).casefold().replace("’", "'")
            )
            normalized = "".join(
                c for c in normalized if unicodedata.category(c) != "Cf"
            )
            if pattern.search(normalized):
                return True
        elif isinstance(item, dict):
            pending.extend(item.keys())
            pending.extend(item.values())
        elif isinstance(item, list):
            pending.extend(item)
    return False


def outside_scope(value: JsonValue) -> bool:
    return matches(value, SCOPE_GUARD)


def blocked_filters(value: JsonValue) -> list[FilterName]:
    return [name for name, pattern in FILTERS.items() if matches(value, pattern)]


def trace_filter(name: FilterName, boundary: str, **metadata: str | int) -> None:
    with traced(
        "content_filter.trigger",
        filter_name=name,
        filter_version=FILTER_VERSION,
        boundary=boundary,
        **metadata,
    ):
        pass
