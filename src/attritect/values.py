"""Value kinds and conversions. C# reads a property's CLR type; this port reads the Python annotation:
str, int, float, bool, datetime (kind "date") or an Enum (kind "enum")."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any

KINDS = ("string", "int", "float", "bool", "date", "enum")

_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2}(\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?$")
_INT = re.compile(r"^-?\d+$")


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def scalar(value: Any) -> Any:
    """A value as a comparable scalar: enums as their value, dates as a sortable UTC string."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, datetime):
        return format_date(value)
    return value


def same(a: Any, b: Any) -> bool:
    if is_number(a) and is_number(b):
        return a == b
    return type(a) is type(b) and a == b


def compare(a: Any, b: Any) -> int:
    """Orders two values; None first, as SQL Server and SQLite do."""
    a, b = scalar(a), scalar(b)
    if same(a, b):
        return 0
    if a is None:
        return -1
    if b is None:
        return 1
    try:
        return -1 if a < b else (1 if a > b else 0)
    except TypeError:
        a, b = str(a), str(b)
        return -1 if a < b else (1 if a > b else 0)


def utc(value: datetime) -> datetime:
    """An aware UTC datetime; a naive one is taken as UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def format_date(value: datetime) -> str:
    """UTC, ISO 8601 with milliseconds, e.g. 2026-12-15T07:21:09.000Z. Sorts as text."""
    value = utc(value)
    return value.strftime("%Y-%m-%dT%H:%M:%S.") + f"{value.microsecond // 1000:03d}Z"


def parse_date(text: str) -> datetime | None:
    text = text.strip()
    if not _DATE.match(text):
        return None
    try:
        return utc(datetime.fromisoformat(text.replace("Z", "+00:00").replace(" ", "T")))
    except ValueError:
        return None


def enum_values(enum: type[Enum]) -> list[Any]:
    return [member.value for member in enum]


def enum_from(enum: type[Enum] | None, value: Any) -> Enum | None:
    """The member whose value (or, failing that, name) is ``value``; None when there is none."""
    if enum is None or isinstance(value, bool):
        return None
    if isinstance(value, enum):
        return value
    for member in enum:
        if same(member.value, value):
            return member
    if isinstance(value, str):
        if _INT.match(value.strip()):
            return enum_from(enum, int(value.strip()))
        for member in enum:
            if member.name == value:
                return member
    return None


def from_text(text: str, kind: str, enum: type[Enum] | None = None) -> Any:
    """Parses text (a claim, a route id, a query filter) to a kind; None when it doesn't parse."""
    trimmed = text.strip()
    if kind == "int":
        return int(trimmed) if _INT.match(trimmed) else None
    if kind == "float":
        try:
            return float(trimmed)
        except ValueError:
            return None
    if kind == "bool":
        return {"true": True, "1": True, "false": False, "0": False}.get(trimmed.lower())
    if kind == "date":
        return parse_date(trimmed)
    if kind == "enum":
        return enum_from(enum, trimmed)
    return text


def humanize(name: str) -> str:
    """"length_meters" or "lengthMeters" -> "Length meters": the default label."""
    words = re.sub(r"[_\-\s]+", " ", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name)).strip().lower()
    return words[:1].upper() + words[1:]


def camel(name: str) -> str:
    """"length_meters" -> "lengthMeters": the JSON name of a property."""
    head, *rest = name.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in rest)


def norm(name: str) -> str:
    """Folds a name for matching: case and underscores are ignored, so "lengthMeters" finds length_meters."""
    return name.replace("_", "").lower()
