"""Parse structured attributes embedded in real-estate VLM descriptions."""

import re

from app.schemas.real_estate import RealEstateDescriptionAttributes

_TAG_PATTERN = re.compile(r"^\s*\|\s*([^:|]+?)\s*:\s*([^|]*?)\s*\|\s*$")
_ASSIGNMENT_PATTERN = re.compile(r'^\s*\$\s*([A-Za-z_]+)\s*=\s*(?:"([^"]*)"|(.*?))\s*$')
_STRING_FIELDS = {"room_type", "furniture", "quality", "details"}
_KEY_ALIASES = {
    "isrealestate": "is_real_estate",
    "roomtype": "room_type",
}


def parse_real_estate_description(description: str) -> RealEstateDescriptionAttributes:
    """Extract supported structured attributes from a VLM description."""
    values: dict[str, bool | str] = {}

    for line in description.splitlines():
        match = _ASSIGNMENT_PATTERN.fullmatch(line)
        if match is None:
            continue
        key = _normalize_key(match.group(1))
        value = match.group(2) if match.group(2) is not None else match.group(3)
        _store_valid_value(values, key, value.strip())

    for line in description.splitlines():
        match = _TAG_PATTERN.fullmatch(line)
        if match is None:
            continue
        _store_valid_value(values, _normalize_key(match.group(1)), match.group(2).strip())

    return RealEstateDescriptionAttributes(**values)


def _normalize_key(key: str) -> str:
    normalized_key = key.strip().lower()
    return _KEY_ALIASES.get(normalized_key, normalized_key)


def _store_valid_value(values: dict[str, bool | str], key: str, value: str) -> None:
    if not value:
        return

    if key == "is_real_estate":
        normalized_value = value.lower()
        if normalized_value == "true":
            values[key] = True
        elif normalized_value == "false":
            values[key] = False
    elif key in _STRING_FIELDS:
        values[key] = value
