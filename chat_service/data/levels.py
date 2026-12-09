"""Levels and breakdowns below the campaign: ad group, ad, keyword, device, country, age, … ("dimensions").

A Google Ads keyword report has one row per campaign × ad group × keyword × match type × day; a Meta breakdown export
one row per campaign × ad set × age × gender × day. The importer keeps such rows at their own level ("grain": the
sorted list of their dimensions) in ``data_detail``, and works out campaign totals from them for ``data_daily`` only
where no campaign-level figures were imported for that day (those always win).

Rows of different grains must never be added together (a keyword report and a device report for the same day hold the
same spend twice), so a query reads exactly one grain: the smallest one that has every dimension it needs.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from chat_service.data.importer import norm

# dimension key → (label, header names seen in exports, compared after normalising)
DIMENSIONS: dict[str, tuple[str, list[str]]] = {
    "ad_group": (
        "Ad group",
        [
            "ad group",
            "ad group name",
            "ad set",
            "ad set name",
            "adset",
            "adset name",
            "line item",
            "line item name",
            "ad squad",
            "ad squad name",
            "campaign group",
        ],
    ),  # fmt: skip
    "ad_group_id": ("Ad group ID", ["ad group id", "ad set id", "adset id", "line item id"]),
    "asset_group": ("Asset group", ["asset group", "asset group name"]),
    "ad": ("Ad", ["ad", "ad name", "creative", "creative name", "ad title", "ad headline"]),
    "ad_id": ("Ad ID", ["ad id", "creative id"]),
    "keyword": ("Keyword", ["keyword", "search keyword", "keyword text", "keyword name", "criterion"]),
    "match_type": ("Match type", ["match type", "keyword match type", "search keyword match type"]),
    "search_term": ("Search term", ["search term", "search query", "search terms"]),
    "device": ("Device", ["device", "device type", "impression device", "device platform", "segments device"]),
    "network": ("Network", ["network with search partners", "ad network type", "network type"]),
    "placement": ("Placement", ["placement", "platform position", "placement name", "where ad showed", "site"]),
    "publisher_platform": ("Publisher platform", ["publisher platform"]),
    "country": ("Country", ["country", "country territory", "country name", "user location country"]),
    "region": ("Region", ["region", "state", "region name", "province", "region matched"]),
    "city": ("City", ["city", "city name", "metro", "dma", "dma region"]),
    "age": ("Age", ["age", "age range", "age group", "age bracket"]),
    "gender": ("Gender", ["gender"]),
    "hour": ("Hour of day", ["hour", "hour of day", "time of day", "hour of the day"]),
    "day_of_week": ("Day of week", ["day of week", "day of the week", "weekday"]),
    "audience": ("Audience", ["audience", "audience segment", "audience name", "user list", "audience list"]),
    "product": ("Product", ["product", "product title", "item id", "product id", "product item id"]),
    "landing_page": ("Landing page", ["landing page", "final url", "landing page url", "expanded landing page"]),
    "conversion_action": ("Conversion action", ["conversion action", "conversion name", "conversion action name"]),
}
ALIASES: dict[str, str] = {name: key for key, (_, names) in DIMENSIONS.items() for name in names}

# Breakdowns a line chart can be split by: few values, each with a fixed colour slot, so a value keeps its colour
# from chart to chart. Values not listed here share the "other" colour.
SPLITTABLE: dict[str, list[str]] = {
    "device": ["Mobile", "Desktop", "Tablet", "TV"],
    "gender": ["Female", "Male"],
    "age": ["18-24", "25-34", "35-44", "45-54", "55-64", "65+"],
    "match_type": ["Exact", "Phrase", "Broad"],
    "network": ["Google Search", "Search partners", "Display Network", "YouTube"],
    "publisher_platform": ["Facebook", "Instagram", "Audience Network", "Messenger", "Threads"],
}
MAX_DIMENSIONS_PER_FILE = 8

_DEVICE = {
    "mobile": "Mobile",
    "mobile phones": "Mobile",
    "mobile phone": "Mobile",
    "smartphone": "Mobile",
    "mobile app": "Mobile",
    "mobile web": "Mobile",
    "iphone": "Mobile",
    "android smartphone": "Mobile",
    "phone": "Mobile",
    "desktop": "Desktop",
    "computers": "Desktop",
    "computer": "Desktop",
    "desktops": "Desktop",
    "pc": "Desktop",
    "tablet": "Tablet",
    "tablets": "Tablet",
    "ipad": "Tablet",
    "android tablet": "Tablet",
    "tv": "TV",
    "tv screens": "TV",
    "connected tv": "TV",
    "ctv": "TV",
    "smart tv": "TV",
}
_GENDER = {
    "male": "Male",
    "m": "Male",
    "men": "Male",
    "female": "Female",
    "f": "Female",
    "women": "Female",
    "unknown": "Unknown",
    "undetermined": "Unknown",
    "u": "Unknown",
}
_MATCH = {
    "exact": "Exact",
    "exact match": "Exact",
    "exact close variant": "Exact",
    "phrase": "Phrase",
    "phrase match": "Phrase",
    "phrase close variant": "Phrase",
    "broad": "Broad",
    "broad match": "Broad",
}
_PUBLISHER = {
    "facebook": "Facebook",
    "instagram": "Instagram",
    "audience network": "Audience Network",
    "messenger": "Messenger",
    "threads": "Threads",
}


def dimension_for(header: str) -> str | None:
    from chat_service.data.fields import header_norm

    return ALIASES.get(header_norm(header))


def label_of(key: str) -> str:
    return DIMENSIONS[key][0] if key in DIMENSIONS else key.replace("_", " ").capitalize()


def clean_value(key: str, value: Any) -> str | None:
    """A dimension cell as text, with the platforms' different spellings of devices, genders, match types and
    publisher platforms made the same ("Mobile phones" and "mobile_app" are both "Mobile"). Empty → None."""
    if value is None:
        return None
    s = str(value).strip()
    if not s or s.lower() in ("--", "-", "n/a", "null", "none"):
        return None
    n = norm(s)
    if key == "device":
        return _DEVICE.get(n, s[:200])
    if key == "gender":
        return _GENDER.get(n, s[:200])
    if key == "match_type":
        return _MATCH.get(n, s[:200])
    if key == "publisher_platform":
        return _PUBLISHER.get(n, s[:200])
    if key == "age":
        m = re.match(r"^(\d{2})\s*[-–to ]+\s*(\d{2})$", s)
        if m:
            return f"{m.group(1)}-{m.group(2)}"
        if re.match(r"^(65|55)\s*\+|^(65|55)\s*(and|or)\s*(over|older|above)", s, re.I):
            return f"{s[:2]}+"
    if isinstance(value, float) and value == int(value):
        return str(int(value))
    return s[:200]


def grain_of(keys: list[str] | set[str]) -> str:
    """A level as stored: its dimension keys, sorted and joined (e.g. 'ad_group|keyword|match_type')."""
    return "|".join(sorted(keys))


def grain_label(grain: str) -> str:
    return " × ".join(label_of(k) for k in grain.split("|")) if grain else "Campaign"


def dims_key(dims: dict[str, str | None]) -> str:
    return hashlib.sha256(json.dumps(dims, sort_keys=True).encode()).hexdigest()[:32]


def pick_grain(grains: list[str], needed: set[str]) -> str | None:
    """The smallest stored level that has every needed dimension (ties: the first alphabetically)."""
    fits = [g for g in grains if needed <= set(g.split("|"))]
    return min(fits, key=lambda g: (len(g.split("|")), g)) if fits else None


def series_slot(dimension: str, value: str) -> int | None:
    """Colour slot (1–6) for a split line, fixed per value; None = the shared 'other' colour."""
    order = SPLITTABLE.get(dimension, [])
    return order.index(value) + 1 if value in order and order.index(value) < 6 else None


__all__ = [
    "ALIASES",
    "DIMENSIONS",
    "SPLITTABLE",
    "clean_value",
    "dimension_for",
    "dims_key",
    "grain_label",
    "grain_of",
    "label_of",
    "pick_grain",
    "series_slot",
]
