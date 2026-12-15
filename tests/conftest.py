"""Shared helpers: the pools sample on a fresh store (in memory, then SQLite), with a fixed clock."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from attritect import CrudEngine, CrudUser, InMemoryStore, SqliteStore
from examples.pools import app

POOLS_ALL = ["crud:pools:*", "crud:cities:view"]
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)


def user(id: str | None, permissions: list[str] = (), tenants: list[str] = (), roles: list[str] = (),
         **claims: list[str]) -> CrudUser:  # type: ignore[assignment]
    return CrudUser(id, tuple(roles), {"permission": list(permissions), "tenant": list(tenants), **claims})


def host() -> CrudUser:
    return user("admin", roles=["host"])


@pytest.fixture(params=["memory", "sqlite"])
def store(request: pytest.FixtureRequest) -> InMemoryStore | SqliteStore:
    return InMemoryStore() if request.param == "memory" else SqliteStore(":memory:")


@pytest.fixture
def engine(store: InMemoryStore | SqliteStore) -> CrudEngine:
    return app.engine(store, clock=lambda: NOW)
