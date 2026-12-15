"""Paging, sorting and f.* filters (C#: PageQuery, SortSpec, PagedResult)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .errors import CrudValidationError


@dataclass
class Sort:
    field: str
    descending: bool = False


@dataclass
class PageQuery:
    """``filters`` holds values by key: "name", "lengthMeters.from", ... (no "f." prefix)."""

    page: int | None = None
    size: int | None = None
    sort: list[Sort] = field(default_factory=list)
    filters: dict[str, str] = field(default_factory=dict)

    @staticmethod
    def of(query: PageQuery | dict[str, Any] | None) -> PageQuery:
        """From a dict such as ``{"page": 1, "size": 20, "sort": "name:asc", "filters": {"name": "x"}}``.
        ``sort`` may also be a list of Sort, (field, descending) pairs or {"field", "descending"} dicts."""
        if isinstance(query, PageQuery):
            return query
        query = query or {}
        raw = query.get("sort") or []
        sort = PageQuery.parse_sort(raw) if isinstance(raw, str) else [_sort(item) for item in raw]
        return PageQuery(
            int(query["page"]) if query.get("page") is not None else None,
            int(query["size"]) if query.get("size") is not None else None,
            sort,
            {str(k): str(v) for k, v in (query.get("filters") or {}).items()},
        )

    @staticmethod
    def parse_sort(text: str) -> list[Sort]:
        """"name:asc,id:desc" -> sort list."""
        result = []
        for part in text.split(","):
            part = part.strip()
            if part:
                name, _, direction = part.partition(":")
                result.append(Sort(name.strip(), direction.strip().lower() == "desc"))
        return result

    @staticmethod
    def from_http(params: dict[str, str]) -> PageQuery:
        """Reads ?page=&size=&sort=name:asc&f.name=... (C#: CrudController.ReadQuery)."""
        filters = {key[2:]: value for key, value in params.items() if len(key) > 2 and key[:2].lower() == "f."}

        def number(name: str) -> int | None:
            raw = params.get(name, "")
            if raw == "":
                return None
            if not re.fullmatch(r"-?\d+", raw):
                raise CrudValidationError(name, f"{name.capitalize()} must be a whole number.")
            return int(raw)

        return PageQuery(number("page"), number("size"), PageQuery.parse_sort(params.get("sort", "")), filters)


def _sort(item: Any) -> Sort:
    if isinstance(item, Sort):
        return item
    if isinstance(item, dict):
        return Sort(str(item["field"]), bool(item.get("descending", False)))
    if isinstance(item, (tuple, list)):
        return Sort(str(item[0]), bool(item[1]) if len(item) > 1 else False)
    return Sort(str(item))


@dataclass
class PagedResult:
    """One page of rows (C#: PagedResult<T>). JSON: { items, total, page, size }. ``items`` are page model objects."""

    items: list[Any]
    total: int
    page: int
    size: int
