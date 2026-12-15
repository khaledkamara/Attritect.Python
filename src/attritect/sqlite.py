"""A SQLite store over the standard library's sqlite3. The engine's filter tree becomes a parameterized WHERE clause;
column names come from page metadata, never from callers. Dates are stored as ISO 8601 UTC text, enums as their
value, bools as 0/1. Missing tables are created as pages are added (use migrations to change them later).

The store registers SQL functions so case-insensitive search folds non-ASCII letters and Arabic normalization works
in SQL. One connection is shared; calls are serialized with a lock, so threaded servers can use one store."""

from __future__ import annotations

import sqlite3
import threading
from datetime import datetime
from enum import Enum
from typing import Any

from . import values as V
from .metadata import Column
from .predicate import Predicate, normalize_arabic
from .query import Sort


def _lower(value: Any) -> Any:
    return value.lower() if isinstance(value, str) else value


def _arabic(value: Any) -> Any:
    return normalize_arabic(value) if isinstance(value, str) else value


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


class SqliteStore:
    def __init__(self, path_or_connection: str | sqlite3.Connection = ":memory:", create_tables: bool = True) -> None:
        if isinstance(path_or_connection, sqlite3.Connection):
            self.connection = path_or_connection
        else:
            self.connection = sqlite3.connect(path_or_connection, check_same_thread=False, isolation_level=None)
        self.create_tables = create_tables
        self.tables: dict[str, dict[str, Column]] = {}
        self._lock = threading.RLock()
        self.connection.execute("PRAGMA case_sensitive_like = ON")
        self.connection.create_function("attritect_lower", 1, _lower, deterministic=True)
        self.connection.create_function("attritect_arabic", 1, _arabic, deterministic=True)

    def define(self, table: str, key_field: str, columns: dict[str, Column]) -> None:
        self.tables[table] = columns
        if not self.create_tables:
            return
        defs = []
        for name, column in columns.items():
            if column.kind in ("int", "bool"):
                sql_type = "INTEGER"
            elif column.kind == "float":
                sql_type = "REAL"
            elif column.kind == "enum" and column.enum is not None and all(isinstance(m.value, int) for m in column.enum):
                sql_type = "INTEGER"
            else:
                sql_type = "TEXT"
            if name == key_field:
                defs.append(quote(name) + (" INTEGER PRIMARY KEY AUTOINCREMENT" if column.kind == "int"
                                           else f" {sql_type} PRIMARY KEY"))
            else:
                defs.append(f"{quote(name)} {sql_type}" + ("" if column.nullable else " NOT NULL"))
        self._run(f"CREATE TABLE IF NOT EXISTS {quote(table)} ({', '.join(defs)})", [])

    def find(self, table: str, where: Predicate, order_by: list[Sort] | None = None, skip: int = 0,
             take: int | None = None) -> list[dict[str, Any]]:
        sql, params = self.where(where)
        query = f"SELECT * FROM {quote(table)} WHERE {sql}"
        if order_by:
            query += " ORDER BY " + ", ".join(quote(o.field) + (" DESC" if o.descending else " ASC") for o in order_by)
        if take is not None or skip > 0:
            query += f" LIMIT {-1 if take is None else int(take)} OFFSET {int(skip)}"
        with self._lock:
            cursor = self.connection.execute(query, params)
            names = [d[0] for d in cursor.description]
            rows = cursor.fetchall()
        return [self._from_db(table, dict(zip(names, row))) for row in rows]

    def count(self, table: str, where: Predicate) -> int:
        sql, params = self.where(where)
        with self._lock:
            return int(self.connection.execute(f"SELECT COUNT(*) FROM {quote(table)} WHERE {sql}", params).fetchone()[0])

    def insert(self, table: str, key_field: str, row: dict[str, Any]) -> dict[str, Any]:
        row = dict(row)
        key = row.get(key_field)
        if key is None or key == "" or (V.is_number(key) and key == 0):
            row.pop(key_field, None)
        names = list(row)
        sql = (f"INSERT INTO {quote(table)} ({', '.join(quote(n) for n in names)}) "
               f"VALUES ({', '.join('?' for _ in names)})")
        with self._lock:
            cursor = self._run(sql, list(row.values()))
            if key_field not in row:
                row[key_field] = cursor.lastrowid
        return row

    def update(self, table: str, key_field: str, key: Any, row: dict[str, Any]) -> None:
        row = {k: v for k, v in row.items() if k != key_field}
        sets = ", ".join(f"{quote(n)} = ?" for n in row)
        self._run(f"UPDATE {quote(table)} SET {sets} WHERE {quote(key_field)} = ?", [*row.values(), key])

    def remove(self, table: str, key_field: str, key: Any) -> None:
        self._run(f"DELETE FROM {quote(table)} WHERE {quote(key_field)} = ?", [key])

    def _run(self, sql: str, params: list[Any]) -> sqlite3.Cursor:
        with self._lock:
            return self.connection.execute(sql, [self._to_db(v) for v in params])

    @staticmethod
    def _to_db(value: Any) -> Any:
        if isinstance(value, Enum):
            return value.value
        if isinstance(value, datetime):
            return V.format_date(value)
        if isinstance(value, bool):
            return int(value)
        return value

    def _from_db(self, table: str, row: dict[str, Any]) -> dict[str, Any]:
        for name, column in self.tables.get(table, {}).items():
            value = row.get(name)
            if value is None:
                continue
            if column.kind == "int":
                row[name] = int(value)
            elif column.kind == "float":
                row[name] = float(value)
            elif column.kind == "bool":
                row[name] = bool(value)
            elif column.kind == "date":
                row[name] = V.parse_date(str(value))
            elif column.kind == "enum":
                row[name] = V.enum_from(column.enum, value)
            else:
                row[name] = str(value)
        return row

    def where(self, predicate: Predicate) -> tuple[str, list[Any]]:
        """Translates a filter tree into a parameterized WHERE clause."""
        params: list[Any] = []
        return self._visit(predicate, params), params

    def _visit(self, p: Predicate, params: list[Any]) -> str:
        if p.kind == "true":
            return "1 = 1"
        if p.kind == "false":
            return "1 = 0"
        if p.kind in ("and", "or"):
            return f" {p.kind.upper()} ".join(f"({self._visit(item, params)})" for item in p.items)
        if p.kind == "not":
            return f"NOT ({self._visit(p.items[0], params)})"
        column = quote(p.field or "")
        text = column
        if p.arabic:
            text = f"attritect_arabic({text})"
        if p.ignore_case:
            text = f"attritect_lower({text})"

        def value(v: Any) -> Any:
            v = self._to_db(V.scalar(v))
            if isinstance(v, str) and p.arabic:
                v = normalize_arabic(v)
            return v.lower() if isinstance(v, str) and p.ignore_case else v

        def param(v: Any) -> str:
            params.append(value(v))
            return "?"

        def like(s: str) -> str:
            return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")

        op = p.op
        if op == "isNull":
            return f"{column} IS {'' if p.value else 'NOT '}NULL"
        if op == "eq":
            return f"{column} IS NULL" if p.value is None else f"{text} = {param(p.value)}"
        if op == "ne":
            return f"{column} IS NOT NULL" if p.value is None else f"({text} <> {param(p.value)} OR {column} IS NULL)"
        if op in ("gt", "gte", "lt", "lte"):
            return f"{text} {dict(gt='>', gte='>=', lt='<', lte='<=')[op]} {param(p.value)}"
        if op == "contains":
            params.append("%" + like(str(value(p.value))) + "%")
            return f"{text} LIKE ? ESCAPE '\\'"
        if op == "startsWith":
            params.append(like(str(value(p.value))) + "%")
            return f"{text} LIKE ? ESCAPE '\\'"
        if op == "in":
            items = list(p.value or [])
            return "1 = 0" if not items else f"{text} IN ({', '.join(param(v) for v in items)})"
        raise ValueError(f"Unknown operator '{op}'.")
