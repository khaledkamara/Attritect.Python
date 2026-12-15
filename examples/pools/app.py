"""Builds the sample engine (C#: AddCrudEngine(...).UseEntityFrameworkCore<AppDbContext>()).

Run it:   python -m examples.pools.app            (from the repository root)
Then:     curl -H "X-User: khaled" -H "X-Permissions: crud:pools:*,crud:cities:view" -H "X-Tenants: 1" \\
               localhost:3000/api/crud/pools
"""

from __future__ import annotations

import os
from datetime import datetime
from typing import Callable

from attritect import CrudEngine, CrudEngineOptions, CrudStore, InMemoryStore, Predicate, SqliteStore
from attritect.http import serve, wsgi_app

from .models import CityModel, PoolEvents, PoolModel


def engine(store: CrudStore | None = None, clock: Callable[[], datetime] | None = None) -> CrudEngine:
    store = store or InMemoryStore()
    result = (CrudEngine(store, CrudEngineOptions(multi_tenancy=True, case_insensitive_text=True), clock=clock)
              .add_pages(CityModel, PoolModel)
              .add_events(PoolModel, PoolEvents())
              .verify())
    if store.count("City", Predicate.true()) == 0:
        for name in ("الإسكندرية", "Cairo"):
            store.insert("City", "id", {"name": name})
    return result


def sqlite(path: str) -> CrudEngine:
    """The sample on a SQLite file, created and seeded on first use."""
    return engine(SqliteStore(path))


if __name__ == "__main__":
    # DEMO ONLY: the caller comes from X-User / X-Permissions / X-Tenants headers. Use real authentication.
    app = wsgi_app(sqlite(os.environ.get("POOLS_DB", "pools.sqlite")))
    serve(app, port=int(os.environ.get("PORT", "3000")))
