"""A store-agnostic filter tree. C# builds LINQ expression trees that EF Core turns into SQL; Python has none, so
the engine builds this small tree and each store translates it: InMemoryStore evaluates it, SqliteStore turns it
into a parameterized WHERE clause. Field names are entity attribute names::

    Predicate.eq("city_id", 3)
    Predicate.and_(Predicate.compare("length_meters", "gte", 25), Predicate.eq("status", Status.OPEN))
"""

from __future__ import annotations

import re
from typing import Any

from . import values as V

_TASHKEEL = re.compile("[ً-ْٰـ]")
_ARABIC = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي"})


def normalize_arabic(text: str) -> str:
    """Arabic normalization (C#: TextNormalization.Arabic): alef forms (أ إ آ ٱ) match ا, ة matches ه, ى matches ي,
    and diacritics (tashkeel) and tatweel are ignored."""
    return _TASHKEEL.sub("", text).translate(_ARABIC)


class Predicate:
    """One node: "true", "false", "and", "or", "not" or "compare".

    Compare operators: "eq", "ne", "gt", "gte", "lt", "lte", "contains", "startsWith", "in" (value is a list)
    or "isNull" (value is True or False).
    """

    __slots__ = ("kind", "items", "field", "op", "value", "ignore_case", "arabic")

    def __init__(self, kind: str, items: tuple[Predicate, ...] = (), field: str | None = None, op: str | None = None,
                 value: Any = None, ignore_case: bool = False, arabic: bool = False) -> None:
        self.kind = kind
        self.items = items
        self.field = field
        self.op = op
        self.value = value
        self.ignore_case = ignore_case
        self.arabic = arabic

    def __repr__(self) -> str:
        if self.kind == "compare":
            return f"Predicate({self.field} {self.op} {self.value!r})"
        return f"Predicate.{self.kind}{list(self.items) if self.items else ''}"

    @staticmethod
    def true() -> Predicate:
        return _TRUE

    @staticmethod
    def false() -> Predicate:
        return _FALSE

    @staticmethod
    def compare(field: str, op: str, value: Any, ignore_case: bool = False, arabic: bool = False) -> Predicate:
        return Predicate("compare", field=field, op=op, value=value, ignore_case=ignore_case, arabic=arabic)

    @staticmethod
    def eq(field: str, value: Any) -> Predicate:
        return Predicate.compare(field, "eq", value)

    @staticmethod
    def in_(field: str, values: list[Any]) -> Predicate:
        return Predicate.compare(field, "in", list(values))

    @staticmethod
    def not_(item: Predicate) -> Predicate:
        return Predicate("not", (item,))

    @staticmethod
    def and_(*items: Predicate | None) -> Predicate:
        """ANDs predicates, dropping "true" and None and short-circuiting on "false"."""
        kept: list[Predicate] = []
        for item in items:
            if item is None or item.kind == "true":
                continue
            if item.kind == "false":
                return _FALSE
            kept.extend(item.items if item.kind == "and" else (item,))
        return _TRUE if not kept else kept[0] if len(kept) == 1 else Predicate("and", tuple(kept))

    @staticmethod
    def or_(*items: Predicate | None) -> Predicate:
        """ORs predicates, dropping "false" and None and short-circuiting on "true"."""
        kept: list[Predicate] = []
        for item in items:
            if item is None or item.kind == "false":
                continue
            if item.kind == "true":
                return _TRUE
            kept.extend(item.items if item.kind == "or" else (item,))
        return _FALSE if not kept else kept[0] if len(kept) == 1 else Predicate("or", tuple(kept))

    def matches(self, row: dict[str, Any]) -> bool:
        """Evaluates the predicate against one row. Used by InMemoryStore and for row-scope checks on new rows."""
        kind = self.kind
        if kind == "true":
            return True
        if kind == "false":
            return False
        if kind == "and":
            return all(item.matches(row) for item in self.items)
        if kind == "or":
            return any(item.matches(row) for item in self.items)
        if kind == "not":
            return not self.items[0].matches(row)
        raw = row.get(self.field or "")
        if self.op == "isNull":
            return (raw is None) == bool(self.value)
        left = self._prepare(raw)
        if self.op == "in":
            return any(V.same(left, self._prepare(candidate)) for candidate in self.value or [])
        right = self._prepare(self.value)
        if self.op == "eq":
            return V.same(left, right)
        if self.op == "ne":
            return not V.same(left, right)
        if left is None or right is None:
            return False  # SQL: NULL compares as unknown
        if self.op == "contains":
            return str(right) in str(left)
        if self.op == "startsWith":
            return str(left).startswith(str(right))
        order = V.compare(left, right)
        return {"gt": order > 0, "gte": order >= 0, "lt": order < 0, "lte": order <= 0}.get(self.op or "", False)

    def _prepare(self, value: Any) -> Any:
        value = V.scalar(value)
        if not isinstance(value, str):
            return value
        if self.arabic:
            value = normalize_arabic(value)
        return value.lower() if self.ignore_case else value


_TRUE = Predicate("true")
_FALSE = Predicate("false")
