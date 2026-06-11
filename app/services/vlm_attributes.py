"""Extract structured attributes embedded in VLM descriptions."""

import re

from app.schemas.normalization import ExtractedVLMAttributes

ATTRIBUTE_ROW = re.compile(r"\|(is_real_estate|room_type|furniture|quality|details): (.*)\|")
NULL_VALUES = {"", "none", "null"}


def parse_vlm_attributes(description: str) -> ExtractedVLMAttributes:
    """Best-effort parse exact structured attribute rows from a VLM description."""
    values: dict[str, bool | str | None] = {}
    for line in description.splitlines():
        match = ATTRIBUTE_ROW.fullmatch(line)
        if match is None:
            continue
        key, raw_value = match.groups()
        value = raw_value.strip()
        if key == "is_real_estate":
            if value == "True":
                values[key] = True
            elif value == "False":
                values[key] = False
        else:
            values[key] = None if value.casefold() in NULL_VALUES else value
    return ExtractedVLMAttributes.model_validate(values)
