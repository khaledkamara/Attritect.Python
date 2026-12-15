"""The pools sample: a shared list of cities and each tenant's pools (C#: the Cities and Pools sample)."""

from __future__ import annotations

import secrets
from datetime import datetime
from enum import Enum
from typing import Annotated

from attritect import (
    CrudPageEvents, Creating, Field, Grid, Key, Lookup, Range, Required, Restricted, RowAction, SafeText, Search,
    ServerSet, Unique, Validating, crud_page,
)


class City:
    """The stored city (C#: the EF entity)."""

    id: int = 0
    name: str = ""


@crud_page("cities", entity=City, title="Cities", item_title="City", tenancy="shared")
class CityModel:
    """A shared list: every tenant reads it, only the host changes it."""

    id: Annotated[int, Key(), Grid(title="Code", sortable=True)] = 0
    name: Annotated[str, Grid(sortable=True), Search("contains", case="insensitive", normalization="arabic"), Field(),
                    Required(), SafeText(100), Unique(per_tenant=False)] = ""


class PoolKind(Enum):
    """An Enum becomes a choice list: the form shows a select, the API takes and returns the value."""

    PUBLIC = "public"
    CLUB = "club"
    SCHOOL = "school"


class Pool:
    """The stored pool. The tenant, the soft delete flag and the audit columns live here, not on the screen."""

    id: int = 0
    tenant_id: int | None = None
    code: str = ""
    name: str = ""
    length_meters: int = 25
    is_indoor: bool = False
    kind: PoolKind = PoolKind.PUBLIC
    city_id: int = 0
    monthly_fee: float | None = None
    is_deleted: bool = False
    created_at: datetime | None = None
    created_by: str | None = None
    modified_at: datetime | None = None
    modified_by: str | None = None
    deleted_at: datetime | None = None
    deleted_by: str | None = None


@crud_page("pools", entity=Pool, title="Pools", item_title="Pool", default_sort="name",
           row_actions=[RowAction("schedule", label="Schedule", icon="calendar", navigate="/pools/{id}/schedule")])
class PoolModel:
    """A tenant's pools: a lookup, a restricted fee, a server-set code and soft delete."""

    id: int = 0
    code: Annotated[str, Grid(title="Code"), ServerSet()] = ""
    name: Annotated[str, Grid(sortable=True), Search("contains"), Field(placeholder="e.g. Smouha Olympic"),
                    Required(), SafeText(100), Unique()] = ""
    length_meters: Annotated[int, Grid(title="Length (m)", sortable=True), Search("between"), Field(),
                             Range(10, 100)] = 25
    is_indoor: Annotated[bool, Grid(title="Indoor"), Search(), Field()] = False
    kind: Annotated[PoolKind, Grid(), Search(), Field()] = PoolKind.PUBLIC
    city_id: Annotated[int, Grid(title="City"), Field(label="City"), Required(), Lookup(CityModel, preload=True)] = 0
    # Only callers with crud:pools:fees:view see it, crud:pools:fees:edit change it.
    monthly_fee: Annotated[float | None, Grid(title="Monthly fee", format="N2"), Field(label="Monthly fee"),
                           Range(0, 100000), Restricted("fees")] = None


class PoolEvents(CrudPageEvents):
    """The pool page's rules (C#: CrudPageEvents<PoolModel>)."""

    def on_validating(self, e: Validating) -> None:
        pool: PoolModel = e.model
        if pool.is_indoor and pool.length_meters > 50:
            e.add_error("length_meters", "Indoor pools are at most 50 m long.")

    def on_creating(self, e: Creating) -> None:
        pool: PoolModel = e.model
        pool.code = "POOL-" + secrets.token_hex(3).upper()
        pool.name = pool.name.strip()
