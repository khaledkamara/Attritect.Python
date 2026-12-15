"""Persistence for the engine (C#: ICrudStore, implemented by Attritect.EntityFrameworkCore). A store receives a
filter tree, sort and paging and runs them where the data lives; the engine never loads a table to filter it.
Rows are dicts keyed by entity attribute name, holding Python values (int, float, bool, str, datetime, Enum)."""

from __future__ import annotations

from functools import cmp_to_key
from typing import Any, Protocol

from . import values as V
from .metadata import Column
from .predicate import Predicate
from .query import Sort


class CrudStore(Protocol):
    def define(self, table: str, key_field: str, columns: dict[str, Column]) -> None:
        """Tells the store about a table when a page is added (column kinds, for stores that convert values)."""
        ...

    def find(self, table: str, where: Predicate, order_by: list[Sort] | None = None, skip: int = 0,
             take: int | None = None) -> list[dict[str, Any]]: ...

    def count(self, table: str, where: Predicate) -> int: ...

    def insert(self, table: str, key_field: str, row: dict[str, Any]) -> dict[str, Any]:
        """Adds a row. When the key is missing (None, 0 or ""), the store assigns one. Returns the stored row."""
        ...

    def update(self, table: str, key_field: str, key: Any, row: dict[str, Any]) -> None: ...

    def remove(self, table: str, key_field: str, key: Any) -> None: ...


def _missing(key: Any) -> bool:
    return key is None or key == "" or (V.is_number(key) and key == 0)


class InMemoryStore:
    """A store in process memory, for tests, demos and single-process apps. Rows are copied in and out."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict[str, Any]]] = {}
        self._sequences: dict[str, int] = {}

    def define(self, table: str, key_field: str, columns: dict[str, Column]) -> None:
        self.tables.setdefault(table, [])

    def find(self, table: str, where: Predicate, order_by: list[Sort] | None = None, skip: int = 0,
             take: int | None = None) -> list[dict[str, Any]]:
        rows = [dict(r) for r in self.tables.get(table, []) if where.matches(r)]
        if order_by:
            def order(a: dict[str, Any], b: dict[str, Any]) -> int:
                for o in order_by:
                    c = V.compare(a.get(o.field), b.get(o.field))
                    if c:
                        return -c if o.descending else c
                return 0
            rows.sort(key=cmp_to_key(order))
        return rows[skip:] if take is None else rows[skip:skip + take]

    def count(self, table: str, where: Predicate) -> int:
        return sum(1 for r in self.tables.get(table, []) if where.matches(r))

    def insert(self, table: str, key_field: str, row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        rows = self.tables.setdefault(table, [])
        key = row.get(key_field)
        if _missing(key):
            self._sequences[table] = self._sequences.get(table, 0) + 1
            row[key_field] = self._sequences[table]
        elif isinstance(key, int):
            self._sequences[table] = max(self._sequences.get(table, 0), key)
        if any(V.same(r[key_field], row[key_field]) for r in rows):
            raise RuntimeError(f"Duplicate key '{row[key_field]}' in '{table}'.")
        rows.append(row)
        return dict(row)

    def update(self, table: str, key_field: str, key: Any, row: dict[str, Any]) -> None:
        rows = self.tables.get(table, [])
        for i, existing in enumerate(rows):
            if V.same(existing[key_field], key):
                rows[i] = dict(row) | {key_field: key}
                return
        raise RuntimeError(f"No row '{key}' in '{table}'.")

    def remove(self, table: str, key_field: str, key: Any) -> None:
        self.tables[table] = [r for r in self.tables.get(table, []) if not V.same(r[key_field], key)]
