"""Extract number claims from free text. English and Chinese forms are supported."""
from __future__ import annotations

import re
from dataclasses import dataclass

_NUM = r"\d[\d,]*(?:\.\d+)?"
_BOUNDARY = r"(?<![A-Za-z0-9_.])"
_SCALE = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "万": 1e4, "亿": 1e8}
_SCALE_RE = "|".join(_SCALE)
_APPROX = ("approximately ", "roughly ", "around ", "nearly ", "about ", "大约", "约", "近", "~", "≈")
_AT_LEAST = ("more than ", "at least ", "over ", "超过", "至少", "逾")
_PRE_RE = "|".join(re.escape(p) for p in _APPROX + _AT_LEAST)

_RANGE = re.compile(rf"{_BOUNDARY}(?P<a>{_NUM})\s?%?\s?(?:[–-]|至|到)\s?(?P<b>{_NUM})\s?(?P<pct>%)?")
_SINGLE = re.compile(
    rf"(?P<pre>{_PRE_RE})?\s?{_BOUNDARY}(?P<n>{_NUM})"
    rf"(?:[A-Za-z]{{1,3}}(?=\+))?(?P<plus>\+)?\s?(?P<scale>{_SCALE_RE})?(?P<plus2>\+)?"
    rf"\s?(?P<pct>%)?(?P<post>\s?(?:以上|余))?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class NumberClaim:
    raw: str
    value: float
    max: float | None = None
    percent: bool = False
    at_least: bool = False
    approx: bool = False

    def key(self) -> tuple:
        """Identity of the number, without the wording around it."""
        return (self.value, self.max, self.percent)


def _num(text: str) -> float:
    return float(text.replace(",", ""))


def _is_year(text: str) -> bool:
    return text.isdigit() and 1990 <= int(text) <= 2100


def extract(text: str) -> list[NumberClaim]:
    claims: list[NumberClaim] = []

    def take_range(m: re.Match) -> str:
        if not m["pct"] and all(_is_year(m[g]) for g in ("a", "b")):
            return " " * len(m.group(0))  # a period such as 2019-2026
        claims.append(NumberClaim(m.group(0).strip(), _num(m["a"]), _num(m["b"]), bool(m["pct"])))
        return " " * len(m.group(0))

    rest = _RANGE.sub(take_range, text)
    for m in _SINGLE.finditer(rest):
        pre = (m["pre"] or "").lower()
        plus = bool(m["plus"] or m["plus2"] or m["post"])
        plain = not (plus or m["pct"] or pre or m["scale"])
        # ponytail: a bare 4-digit number from 1990 to 2100 is read as a year and skipped.
        # Upgrade to explicit date parsing if a real metric falls in that range.
        if plain and _is_year(m["n"]):
            continue
        claims.append(
            NumberClaim(
                raw=m.group(0).strip(),
                value=_num(m["n"]) * _SCALE.get((m["scale"] or "").lower(), 1),
                percent=bool(m["pct"]),
                at_least=plus or pre in _AT_LEAST,
                approx=pre in _APPROX,
            )
        )
    return claims
