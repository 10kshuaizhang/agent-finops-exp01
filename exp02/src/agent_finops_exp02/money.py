"""Decimal helpers. Prices and ratios use Decimal; do not round before breakpoint comparisons."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Optional


def D(value) -> Decimal:
    if isinstance(value, Decimal):
        return value
    if value is None:
        raise ValueError("cannot convert None to Decimal")
    return Decimal(str(value))


def parse_decimal_list(text: str) -> list[Decimal]:
    parts = [p.strip() for p in text.split(",") if p.strip() != ""]
    if not parts:
        raise ValueError("expected a comma-separated list of numbers")
    out = []
    for p in parts:
        try:
            out.append(D(p))
        except InvalidOperation as e:
            raise ValueError(f"invalid decimal {p!r}") from e
    return out


def parse_int_list(text: str) -> list[int]:
    parts = [p.strip() for p in text.split(",") if p.strip() != ""]
    if not parts:
        raise ValueError("expected a comma-separated list of integers")
    out = []
    for p in parts:
        if not p.lstrip("-").isdigit():
            raise ValueError(f"invalid integer {p!r}")
        out.append(int(p))
    return out


def dec_to_str(value: Optional[Decimal]) -> str:
    """Canonical exact decimal string, or empty if the unit cost is undefined (None)."""
    if value is None:
        return ""
    d = D(value)
    if d == d.to_integral():
        return format(d.quantize(Decimal("1")), "f")
    s = format(d.normalize(), "f")
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def dec_to_display(value: Optional[Decimal], places: int = 2) -> str:
    """Display helper only — never used for equality or breakpoint tests."""
    if value is None:
        return "null"
    q = Decimal("1").scaleb(-places)
    return format(D(value).quantize(q), "f")
