import re
import unicodedata

from pydantic import JsonValue

SCOPE_GUARD = re.compile(r"\b(?:dowry|gifts?|dahej|dehej|jahez|dower)\b|दहेज|उपहार")


def outside_scope(value: JsonValue) -> bool:
    if isinstance(value, str):
        normalized = unicodedata.normalize("NFKC", value).casefold()
        normalized = "".join(c for c in normalized if unicodedata.category(c) != "Cf")
        return bool(SCOPE_GUARD.search(normalized))
    if isinstance(value, dict):
        return any(
            outside_scope(key) or outside_scope(item) for key, item in value.items()
        )
    if isinstance(value, list):
        return any(outside_scope(item) for item in value)
    return False
