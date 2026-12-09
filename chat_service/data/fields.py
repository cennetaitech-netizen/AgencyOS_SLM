"""Every column an export has, not just the core five: what each extra field is and how it adds up.

An export from Google Ads, Meta or LinkedIn can carry dozens or hundreds of columns besides spend, impressions,
clicks, conversions and revenue. Each one is kept per campaign per day (``data_daily.extra``) and described once per
organisation in the field catalogue (``data_fields``): its label, its type, and — what matters most — how it adds up
across days and campaigns. Spend and video views add up; impression share and quality score are weighted averages;
reach and frequency can't be added up at all (the same person counts on several days).

Common platform fields are recognised by name (``KNOWN``). Anything else is worked out from the header and the
values, and an editor can correct it in the Fields screen.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from chat_service.data.importer import _CURRENCY_SUFFIX, FIELDS, norm

Unit = Literal["money", "count", "number", "percent", "text"]
Aggregation = Literal["sum", "weighted_avg", "avg", "last", "none"]
WEIGHTS = ("impressions", "clicks", "conversions", "spend")
UNITS = ("money", "count", "number", "percent", "text")
AGGREGATIONS = ("sum", "weighted_avg", "avg", "last", "none")
HOW = {
    "sum": "added up",
    "weighted_avg": "average weighted by {weight}",
    "avg": "plain average",
    "last": "latest value",
    "none": "can't be added up across days or campaigns",
}
# Names a field can't take: the core measures and the ratios worked out from them.
RESERVED = {
    "date",
    "day",
    "client",
    "campaign",
    "campaign_id",
    "platform",
    "spend",
    "impressions",
    "clicks",
    "conversions",
    "revenue",
    "ctr_pct",
    "cpc",
    "cpm",
    "cpa",
    "roas",
}
MAX_FIELDS_PER_FILE = 500
MAX_TEXT = 200


@dataclass
class FieldDef:
    key: str
    label: str
    unit: Unit
    aggregation: Aggregation
    weight: str | None = None

    def to_json(self) -> dict[str, Any]:
        return asdict(self)

    def how(self) -> str:
        return HOW[self.aggregation].format(weight=self.weight or "impressions")

    @property
    def numeric(self) -> bool:
        return self.unit != "text"


def _k(key: str, label: str, unit: Unit, agg: Aggregation = "sum", weight: str | None = None) -> FieldDef:
    return FieldDef(key, label, unit, agg, weight)


_IMPR = "impressions"
# Header (normalised, currency suffix removed) → field. Several platforms' names for the same thing share a key.
KNOWN: dict[str, FieldDef] = {}
for names, fd in [
    # Google Ads: auction and impression share (percentages of eligible impressions)
    (
        ["search impr share", "search impression share"],
        _k("search_impr_share", "Search impr. share", "percent", "weighted_avg", _IMPR),
    ),
    (
        ["search lost is budget", "search lost impression share budget", "search lost impr share budget"],
        _k("search_lost_is_budget", "Search lost IS (budget)", "percent", "weighted_avg", _IMPR),
    ),
    (
        ["search lost is rank", "search lost impression share rank", "search lost impr share rank"],
        _k("search_lost_is_rank", "Search lost IS (rank)", "percent", "weighted_avg", _IMPR),
    ),
    (
        ["search top is", "search top impression share"],
        _k("search_top_is", "Search top IS", "percent", "weighted_avg", _IMPR),
    ),
    (
        ["search abs top is", "search absolute top impression share"],
        _k("search_abs_top_is", "Search abs. top IS", "percent", "weighted_avg", _IMPR),
    ),
    (
        ["impr top", "top impression rate", "impr top percent"],
        _k("top_impr_rate", "Impr. (Top) %", "percent", "weighted_avg", _IMPR),
    ),
    (
        ["impr abs top", "absolute top impression rate", "impr abs top percent"],
        _k("abs_top_impr_rate", "Impr. (Abs. Top) %", "percent", "weighted_avg", _IMPR),
    ),
    (
        ["display impr share", "content impr share", "display impression share"],
        _k("display_impr_share", "Display impr. share", "percent", "weighted_avg", _IMPR),
    ),
    (["quality score", "qual score"], _k("quality_score", "Quality score", "number", "weighted_avg", _IMPR)),
    (["optimization score", "optimisation score"], _k("optimization_score", "Optimisation score", "percent", "last")),
    # Rates the platform worked out (kept as reported; the core CTR/CPC/CPM/CPA are recomputed from totals)
    (
        ["ctr", "click through rate", "ctr all", "link ctr"],
        _k("platform_ctr", "CTR (as reported)", "percent", "weighted_avg", _IMPR),
    ),
    (
        ["avg cpc", "cpc", "average cpc", "cpc all", "cost per link click"],
        _k("platform_cpc", "Avg. CPC (as reported)", "money", "weighted_avg", "clicks"),
    ),
    (
        ["avg cpm", "cpm", "average cpm", "cpm cost per 1000 impressions"],
        _k("platform_cpm", "Avg. CPM (as reported)", "money", "weighted_avg", _IMPR),
    ),
    (
        ["conv rate", "conversion rate", "conv rate percent"],
        _k("platform_conv_rate", "Conv. rate (as reported)", "percent", "weighted_avg", "clicks"),
    ),
    (
        ["cost conv", "cost per conversion", "cost per result", "cost per lead", "cost per purchase"],
        _k("platform_cpa", "Cost per conv. (as reported)", "money", "weighted_avg", "conversions"),
    ),
    (
        ["roas", "purchase roas", "conv value cost", "purchase roas return on ad spend"],
        _k("platform_roas", "ROAS (as reported)", "number", "weighted_avg", "spend"),
    ),
    # Reach and frequency: the same person counts on several days, so they can't be added up
    (["reach", "accounts center accounts reached", "unique reach"], _k("reach", "Reach", "count", "none")),
    (["frequency", "avg frequency", "average frequency"], _k("frequency", "Frequency", "number", "none")),
    # Video
    (["video views", "views", "video plays", "plays"], _k("video_views", "Video views", "count")),
    (["thruplays", "thruplay"], _k("thruplays", "ThruPlays", "count")),
    (["3 second video plays", "3 second video views"], _k("video_3s_plays", "3-second video plays", "count")),
    (
        ["video played to 25", "video plays at 25", "video p25", "video watches at 25"],
        _k("video_p25", "Video played to 25%", "count"),
    ),
    (
        ["video played to 50", "video plays at 50", "video p50", "video watches at 50"],
        _k("video_p50", "Video played to 50%", "count"),
    ),
    (
        ["video played to 75", "video plays at 75", "video p75", "video watches at 75"],
        _k("video_p75", "Video played to 75%", "count"),
    ),
    (
        ["video played to 100", "video plays at 100", "video p100", "video completions", "video watches at 100"],
        _k("video_p100", "Video played to 100%", "count"),
    ),
    (["view rate", "video view rate"], _k("view_rate", "View rate", "percent", "weighted_avg", _IMPR)),
    (["avg cpv", "cpv", "cost per view"], _k("cpv", "Avg. CPV", "money", "weighted_avg", _IMPR)),
    # Engagement and actions
    (
        ["engagements", "post engagements", "post engagement", "total engagements"],
        _k("engagements", "Engagements", "count"),
    ),
    (["interactions"], _k("interactions", "Interactions", "count")),
    (["landing page views", "website landing page views"], _k("landing_page_views", "Landing page views", "count")),
    (["add to cart", "adds to cart", "website adds to cart"], _k("adds_to_cart", "Adds to cart", "count")),
    (
        ["checkouts initiated", "initiate checkout", "website checkouts initiated"],
        _k("checkouts_initiated", "Checkouts initiated", "count"),
    ),
    (["registrations completed", "complete registration", "sign ups"], _k("registrations", "Registrations", "count")),
    (["app installs", "mobile app installs", "installs"], _k("app_installs", "App installs", "count")),
    (["view through conv", "view through conversions"], _k("view_through_conv", "View-through conv.", "count")),
    (["all conv", "all conversions"], _k("all_conversions", "All conv.", "count")),
    (["all conv value", "all conversions value"], _k("all_conv_value", "All conv. value", "money")),
    (["likes", "post reactions", "reactions"], _k("reactions", "Reactions", "count")),
    (["shares", "post shares"], _k("shares", "Shares", "count")),
    (["comments", "post comments"], _k("comments", "Comments", "count")),
    (["follows", "page likes", "new followers"], _k("follows", "Follows", "count")),
    (["leads", "lead form submissions", "on facebook leads"], _k("leads", "Leads", "count")),
    (["purchases", "website purchases"], _k("purchases", "Purchases", "count")),
    # Settings that are values on the day, not amounts to add up
    (
        ["budget", "daily budget", "campaign budget", "ad set budget"],
        _k("budget_daily", "Budget (as set)", "money", "last"),
    ),
    (["bid strategy type", "bid strategy", "bidding strategy"], _k("bid_strategy", "Bid strategy", "text", "last")),
    (
        ["campaign type", "advertising channel type", "campaign subtype"],
        _k("campaign_type", "Campaign type", "text", "last"),
    ),
    (["campaign status", "status", "delivery", "campaign delivery"], _k("campaign_status", "Status", "text", "last")),
    (["objective", "campaign objective"], _k("objective", "Objective", "text", "last")),
    (["currency", "currency code"], _k("currency_code", "Currency", "text", "last")),
]:
    for n in names:
        KNOWN[n] = fd

_CORE_ALIASES = {n for names in FIELDS.values() for n in names}
_MONEY = re.compile(r"\b(cost|spend|spent|value|revenue|budget|price|amount|cpc|cpm|cpa|cpv|cpl|cpi|bid)\b")
_PERCENT = re.compile(r"\b(rate|share|percent|pct|ctr|ratio)\b|%")
_PER = re.compile(r"\b(avg|average|per|cpc|cpm|cpa|cpv|cpl|cpi)\b")
_NO_VALUE = {"", "-", "--", "—", "n/a", "na", "null", "none", " --"}


def header_norm(header: str) -> str:
    return _CURRENCY_SUFFIX.sub("", norm(header))


def field_key(header: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", header_norm(header)).strip("_")[:48] or "field"
    if key[0].isdigit():
        key = f"f_{key}"[:48]
    return f"{key}_x" if key in RESERVED else key


def parse_value(v: Any, unit: Unit) -> Any:
    """A cell as the field's type: a number (or text for text fields); None when the cell is empty or '--'.
    Raises ValueError for text in a number field. '< 10%' and '> 90%' (Google's impression share) read as 10 / 90."""
    if v is None:
        return None
    if unit == "text":
        s = str(v).strip()
        return s[:MAX_TEXT] if s and s.lower() not in _NO_VALUE else None
    if isinstance(v, bool):
        raise ValueError("not a number")
    if isinstance(v, int | float | Decimal):
        d = Decimal(str(v))  # note: an Excel cell formatted as 12.5% arrives as 0.125 and is kept as that
    else:
        s = str(v).strip()
        if s.lower() in _NO_VALUE:
            return None
        s = re.sub(r"^[<>]\s*", "", s)
        s = re.sub(r"(?i)^(rs\.?|inr|usd|eur|gbp)\s*|\s*(inr|usd|eur|gbp)$", "", s)
        s = s.replace("₹", "").replace("$", "").replace("€", "").replace("£", "").replace(",", "").replace(" ", "")
        s = s.removesuffix("%")
        if s.startswith("(") and s.endswith(")"):
            s = "-" + s[1:-1]
        try:
            d = Decimal(s)
        except InvalidOperation as exc:
            raise ValueError(f"not a number: {str(v)[:30]!r}") from exc
    if not d.is_finite():
        raise ValueError("not a number")
    return int(d) if unit == "count" and d == d.to_integral_value() else float(round(d, 6))


def infer(header: str, values: list[Any]) -> FieldDef:
    """What a column holds, from its name and its values."""
    h = header_norm(header)
    if h in KNOWN:
        known = KNOWN[h]
        return FieldDef(known.key, known.label, known.unit, known.aggregation, known.weight)
    label = str(header).strip()[:200] or "Unnamed column"
    filled = [v for v in values if v is not None and str(v).strip().lower() not in _NO_VALUE]
    numeric = 0
    integers = True
    percent_marks = 0
    for v in filled:
        try:
            n = parse_value(v, "number")
        except ValueError:
            continue
        numeric += 1
        integers = integers and float(n) == int(n)
        percent_marks += isinstance(v, str) and v.strip().endswith("%")
    key = field_key(header)
    per = bool(_PER.search(h)) or "/" in str(header)  # "Cost / conv.", "Avg. CPC": a rate, not a total
    if not filled or numeric < 0.8 * len(filled):
        return FieldDef(key, label, "text", "last")
    if percent_marks or _PERCENT.search(h):
        return FieldDef(key, label, "percent", "weighted_avg", "clicks" if "conv" in h else "impressions")
    if _MONEY.search(h):
        if per:
            weight = (
                "clicks"
                if "cpc" in h or "click" in h
                else "conversions"
                if re.search(r"conv|cpa|result", h)
                else "impressions"
            )
            return FieldDef(key, label, "money", "weighted_avg", weight)
        return FieldDef(key, label, "money", "sum")
    if per:
        return FieldDef(key, label, "number", "weighted_avg", "impressions")
    return FieldDef(key, label, "count" if integers else "number", "sum")


def is_core_alias(header: str) -> bool:
    return header_norm(header) in _CORE_ALIASES


@dataclass
class Catalogue:
    """An organisation's known fields, so a column seen before keeps its key, type and rule."""

    defs: dict[str, FieldDef]
    aliases: dict[str, str]  # normalised header → field key
    dimensions: dict[str, str] = field(default_factory=dict)  # normalised header → breakdown key (custom ones too)

    def dimension(self, header: str) -> str | None:
        """The breakdown a column is (ad group, keyword, device, … or one the organisation marked), if any."""
        from chat_service.data.levels import dimension_for

        return self.dimensions.get(header_norm(header)) or dimension_for(header)

    def resolve(self, header: str, values: list[Any]) -> tuple[FieldDef, bool]:
        """The field for a column, and whether it's new to the organisation."""
        key = self.aliases.get(header_norm(header))
        if key in self.defs:
            return self.defs[key], False
        fd = infer(header, values)
        if fd.key in self.defs:
            return self.defs[fd.key], False
        return fd, True


class Combiner:
    """Adds up one field over several file rows for the same campaign and day (e.g. an ad-set level export),
    following the field's rule."""

    def __init__(self) -> None:
        self.parts: dict[str, list[float]] = {}  # key → [sum of value(×weight), sum of weights or count]
        self.last: dict[str, Any] = {}
        self.dropped: set[str] = set()

    def add(self, fd: FieldDef, value: Any, weights: dict[str, float], first: bool) -> None:
        if value is None:
            return
        k = fd.key
        if fd.aggregation == "sum":
            p = self.parts.setdefault(k, [0.0, 1.0])
            p[0] += float(value)
        elif fd.aggregation == "weighted_avg":
            w = float(weights.get(fd.weight or "impressions") or 0)
            p = self.parts.setdefault(k, [0.0, 0.0])
            p[0] += float(value) * w
            p[1] += w
            self.last.setdefault(k, value)  # if every row has zero weight, keep the first value
        elif fd.aggregation == "avg":
            p = self.parts.setdefault(k, [0.0, 0.0])
            p[0] += float(value)
            p[1] += 1
        elif fd.aggregation == "none" and not first:
            self.dropped.add(k)  # reach on two ad sets can't be added: leave it empty for this day
        else:
            self.last[k] = value

    def result(self, defs: dict[str, FieldDef]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for k, v in self.last.items():
            if k not in self.dropped and k not in self.parts:
                out[k] = v
        for k, (num, den) in self.parts.items():
            fd = defs[k]
            if fd.aggregation == "sum":
                out[k] = int(num) if fd.unit == "count" and num == int(num) else round(num, 6)
            elif den:
                out[k] = round(num / den, 6)
            elif k in self.last:
                out[k] = self.last[k]
        return out


__all__ = [
    "AGGREGATIONS",
    "Catalogue",
    "KNOWN",
    "UNITS",
    "WEIGHTS",
    "Combiner",
    "FieldDef",
    "field_key",
    "infer",
    "is_core_alias",
    "parse_value",
]
