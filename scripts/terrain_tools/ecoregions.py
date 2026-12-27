"""Shared ecoregion identifiers and color encodings used by CSV and raster builders."""

REQUIRED_COLUMNS = [
    "ECO_ID",
    "ECO_NAME",
    "BIOME_NUM",
    "BIOME_NAME",
    "REALM",
    "COLOR",
    "COLOR_BIO",
    "UNIQUE_ECOREGION_COLOR",
]


def normalize_eco_id(value: object) -> int:
    text = str(value).strip()
    if not text:
        raise ValueError("Empty ECO_ID value")
    number = float(text)
    if not number.is_integer():
        raise ValueError(f"ECO_ID must be integral, got {value!r}")
    return int(number)


def parse_hex_rgb(hex_value: str) -> tuple[int, int, int]:
    value = hex_value.strip()
    if len(value) != 7 or not value.startswith("#"):
        raise ValueError(f"Invalid hex color {hex_value!r}; expected #RRGGBB")
    return int(value[1:3], 16), int(value[3:5], 16), int(value[5:7], 16)


def rgb_to_int(rgb: tuple[int, int, int]) -> int:
    return (rgb[0] << 16) | (rgb[1] << 8) | rgb[2]
