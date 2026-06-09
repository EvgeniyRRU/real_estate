from app.services.real_estate_description_parser import parse_real_estate_description


def test_parse_real_estate_description_extracts_supported_attributes() -> None:
    description = """
    A neatly arranged bedroom.

    |is_real_estate: True|
    |room_type: bedroom|
    |furniture: bed, side table|
    |quality: modern|
    |details: wooden floor, white walls, large window with curtains|
    """

    attributes = parse_real_estate_description(description)

    assert attributes.model_dump() == {
        "is_real_estate": True,
        "room_type": "bedroom",
        "furniture": "bed, side table",
        "quality": "modern",
        "details": "wooden floor, white walls, large window with curtains",
    }


def test_parse_real_estate_description_tolerates_case_whitespace_and_incomplete_tags() -> None:
    description = """
    Prose: with an unrelated colon.
    | ROOM_TYPE :  Bedroom  |
    |is_REAL_estate: FALSE|
    |furniture:   |
    |quality modern|
    |unsupported: ignored|
    """

    attributes = parse_real_estate_description(description)

    assert attributes.model_dump() == {
        "is_real_estate": False,
        "room_type": "Bedroom",
        "furniture": None,
        "quality": None,
        "details": None,
    }


def test_parse_real_estate_description_uses_last_valid_non_empty_value() -> None:
    description = """
    |room_type: kitchen|
    |room_type: |
    |room_type: bedroom|
    |is_real_estate: true|
    |is_real_estate: unknown|
    """

    attributes = parse_real_estate_description(description)

    assert attributes.room_type == "bedroom"
    assert attributes.is_real_estate is True


def test_parse_real_estate_description_returns_null_attributes_without_tags() -> None:
    attributes = parse_real_estate_description("A bright room without structured tags.")

    assert attributes.model_dump() == {
        "is_real_estate": None,
        "room_type": None,
        "furniture": None,
        "quality": None,
        "details": None,
    }


def test_parse_real_estate_description_uses_dollar_assignments_as_fallback() -> None:
    description = """
    $isRealEstate = True
    $roomType = "Living room/Kitchen combination"
    $quality = "High - Modern, well-designed interior with quality materials and finishes."
    $details = "An upscale, contemporary property."

    |room_type: thanks Living room/Kitchen combination|
    |details: Final summarized details.|
    """

    attributes = parse_real_estate_description(description)

    assert attributes.model_dump() == {
        "is_real_estate": True,
        "room_type": "thanks Living room/Kitchen combination",
        "furniture": None,
        "quality": "High - Modern, well-designed interior with quality materials and finishes.",
        "details": "Final summarized details.",
    }
