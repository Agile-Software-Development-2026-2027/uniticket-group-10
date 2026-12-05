"""Decode the authenticated user's Italian tax code for the agent context."""

from codicefiscale import codicefiscale


def decode_taxpayer_id(taxpayer_id: str) -> dict[str, str | None] | None:
    """Decode an Italian taxpayer ID into birth details and gender (male/female).

    The inferred birth century requires confirmation. Foreign birthplaces return
    a country and province EE, with no city. Invalid IDs return None.
    """
    try:
        decoded = codicefiscale.decode(taxpayer_id.strip().upper())
    except ValueError:
        return None

    birthplace = decoded["birthplace"]
    foreign = birthplace["province"] == "EE"
    return {
        "taxpayer_id": decoded["code"],
        "date": decoded["birthdate"].date().isoformat(),
        "gender": "male" if decoded["gender"] == "M" else "female",
        "province": birthplace["province"],
        "city": None if foreign else birthplace["name"],
        "country": birthplace["name"] if foreign else "Italia",
    }
