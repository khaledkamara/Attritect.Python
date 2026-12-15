"""The engine's behavior on the pools sample, on both stores."""

from __future__ import annotations

import re

import pytest

from attritect import (
    CrudConflictError, CrudEngine, CrudForbiddenError, CrudNotFoundError, CrudValidationError, Predicate,
    TenantContext,
)
from examples.pools.models import CityModel, PoolKind, PoolModel

from .conftest import NOW, POOLS_ALL, host, user


def tenant1(engine: CrudEngine):
    return engine.session(user("khaled", POOLS_ALL, ["1"])).page(PoolModel)


def tenant2(engine: CrudEngine):
    return engine.session(user("mona", POOLS_ALL, ["2"])).page(PoolModel)


def names(result) -> list[str]:
    return [item.name for item in result.items]


def test_permissions_are_deny_by_default(engine):
    with pytest.raises(CrudForbiddenError):
        engine.session(user(None)).page(PoolModel).list()
    with pytest.raises(CrudForbiddenError):
        engine.session(user("x", [], ["1"])).page(PoolModel).list()
    viewer = engine.session(user("x", ["crud:pools:view"], ["1"])).page(PoolModel)
    assert viewer.list().total == 0
    with pytest.raises(CrudForbiddenError):
        viewer.create({"name": "A", "cityId": 1})


def test_wildcards_the_host_role_and_explicit_purge(engine):
    s = engine.session(user("x", ["crud:*"], ["1"]))
    assert s.permissions.is_allowed("pools", "delete")
    assert not s.permissions.is_allowed("pools", "purge"), "purge needs crud:pools:purge exactly"
    assert engine.session(host()).permissions.is_allowed("pools", "purge")


def test_create_maps_only_fields_stamps_tenant_and_audit_and_runs_events(engine, store):
    saved = tenant1(engine).create({"name": "  Smouha ", "lengthMeters": 50, "cityId": 1, "code": "HACK",
                                    "tenantId": 2, "id": 99, "kind": "club"})
    assert saved.name == "Smouha"
    assert re.fullmatch(r"POOL-[0-9A-F]{6}", saved.code), "server-set value comes from the event, not the caller"
    assert saved.id != 99
    assert saved.kind is PoolKind.CLUB
    [row] = store.find("Pool", Predicate.true())
    assert row["tenant_id"] == 1, "the tenant comes from the caller, never the body"
    assert row["created_by"] == "khaled"
    assert row["created_at"] == NOW
    assert row["is_deleted"] is False


def test_python_names_work_in_input_too(engine):
    saved = tenant1(engine).create({"name": "Snake", "length_meters": 40, "city_id": 2})
    assert (saved.length_meters, saved.city_id) == (40, 2)
    assert engine.dump(saved)["lengthMeters"] == 40


def test_tenants_cant_see_or_change_each_others_rows(engine):
    mine = tenant1(engine).create({"name": "Mine", "cityId": 1})
    other = tenant2(engine)
    assert other.list().total == 0
    with pytest.raises(CrudNotFoundError):
        other.get(mine.id)
    with pytest.raises(CrudNotFoundError):
        other.update(mine.id, {"name": "Stolen", "cityId": 1})
    with pytest.raises(CrudNotFoundError):
        other.delete(mine.id)
    assert engine.session(host()).page(PoolModel).list().total == 1, "the host sees every tenant"


def test_a_forged_tenant_is_refused_and_a_tenant_page_needs_an_active_tenant(engine):
    with pytest.raises(CrudForbiddenError):
        TenantContext.resolve(user("khaled", POOLS_ALL, ["1"]), "2")
    two = user("x", POOLS_ALL, ["1", "2"])
    with pytest.raises(CrudForbiddenError, match="active tenant"):
        engine.session(two).page(PoolModel).list()
    assert engine.session(two, TenantContext.resolve(two, "2")).page(PoolModel).list().total == 0


def test_shared_pages_everyone_reads_only_the_host_writes(engine):
    cities = engine.session(user("x", ["crud:cities:*"], ["1"])).page(CityModel)
    assert cities.list().total == 2
    with pytest.raises(CrudForbiddenError):
        cities.create({"name": "Giza"})
    assert engine.session(host()).page(CityModel).create({"name": "Giza"}).name == "Giza"


def test_validation_errors_come_back_together_per_field(engine):
    pools = tenant1(engine)
    with pytest.raises(CrudValidationError) as error:
        pools.create({"name": "<script>", "lengthMeters": 60, "isIndoor": True, "cityId": 42})
    assert sorted(error.value.errors) == ["cityId", "lengthMeters", "name"]
    assert "Indoor pools" in error.value.errors["lengthMeters"][0]
    assert "isn't a valid choice" in error.value.errors["cityId"][0]
    with pytest.raises(CrudValidationError) as error:
        pools.create({"name": "", "cityId": 1, "lengthMeters": 5})
    assert "Name is required" in error.value.errors["name"][0]
    assert "between 10 and 100" in error.value.errors["lengthMeters"][0]
    with pytest.raises(CrudValidationError) as error:
        pools.create({"name": "X", "cityId": 1, "lengthMeters": "long"})
    assert "must be a whole number" in error.value.errors["lengthMeters"][0]
    with pytest.raises(CrudValidationError) as error:
        pools.create({"name": "X", "cityId": 1, "lengthMeters": True})
    assert "must be a whole number" in error.value.errors["lengthMeters"][0], "a bool isn't a number"
    with pytest.raises(CrudValidationError) as error:
        pools.create({"name": "X", "cityId": 1, "kind": "hotel"})
    assert "must be one of" in error.value.errors["kind"][0]


def test_unique_is_per_tenant_by_default_and_ignores_the_row_being_edited(engine):
    a = tenant1(engine)
    first = a.create({"name": "Olympic", "cityId": 1})
    with pytest.raises(CrudValidationError) as error:
        a.create({"name": "olympic", "cityId": 2})
    assert "already used" in error.value.errors["name"][0], "case-insensitive text"
    a.update(first.id, {"name": "Olympic", "cityId": 2})
    tenant2(engine).create({"name": "Olympic", "cityId": 1})
    assert not a.is_unique("name", "Olympic")
    assert a.is_unique("name", "Olympic", first.id)


def test_search_operators_sort_paging_and_unknown_filters(engine):
    pools = tenant1(engine)
    for name, length, indoor in [("Smouha", 50, False), ("Sporting", 25, True), ("Stanley", 33, False),
                                 ("Miami", 12, True)]:
        pools.create({"name": name, "lengthMeters": length, "isIndoor": indoor, "cityId": 1})
    between = pools.list({"filters": {"lengthMeters.from": "20", "lengthMeters.to": "40"},
                          "sort": "lengthMeters:desc"})
    assert names(between) == ["Stanley", "Sporting"]
    assert names(pools.list({"filters": {"name": "S"}})) == ["Smouha", "Sporting", "Stanley"]
    assert names(pools.list({"filters": {"name": "TAN"}})) == ["Stanley"], "case-insensitive"
    assert names(pools.list({"filters": {"isIndoor": "true"}})) == ["Miami", "Sporting"]
    page2 = pools.list({"page": 2, "size": 3})
    assert page2.total == 4
    assert names(page2) == ["Stanley"]
    assert pools.list({"size": 1000}).size == 100, "size is capped"
    for bad in [{"filters": {"code": "x"}}, {"sort": "code"}, {"filters": {"lengthMeters": "x"}},
                {"filters": {"lengthMeters.from": "x"}}, {"page": 0}]:
        with pytest.raises(CrudValidationError):
            pools.list(bad)


def test_enums_are_choices_in_filters_and_forms(engine):
    pools = tenant1(engine)
    pools.create({"name": "Club pool", "cityId": 1, "kind": "club"})
    pools.create({"name": "School pool", "cityId": 1, "kind": PoolKind.SCHOOL})
    assert names(pools.list({"filters": {"kind": "club"}})) == ["Club pool"]
    with pytest.raises(CrudValidationError):
        pools.list({"filters": {"kind": "hotel"}})
    kind = next(f for f in pools.schema()["fields"] if f["name"] == "kind")
    assert kind["input"] == "select"
    assert [c["value"] for c in kind["choices"]] == ["public", "club", "school"]
    assert kind["choices"][0]["text"] == "Public"


def test_arabic_normalization_and_case_insensitive_search(engine):
    cities = engine.session(user("x", ["crud:cities:view"], ["1"])).page(CityModel)
    assert [c.id for c in cities.list({"filters": {"name": "اسكندريه"}}).items] == [1]
    assert [c.id for c in cities.list({"filters": {"name": "CAIRO"}}).items] == [2]
    assert [o["text"] for o in cities.lookup("cai")] == ["Cairo"]


def test_restricted_fields_are_hidden_not_filterable_and_kept_on_save(engine):
    finance = engine.session(user("f", [*POOLS_ALL, "crud:pools:fees:view", "crud:pools:fees:edit"], ["1"]))
    finance = finance.page(PoolModel)
    pool = finance.create({"name": "Fee pool", "cityId": 1, "monthlyFee": 900})
    assert pool.monthly_fee == 900.0 and isinstance(pool.monthly_fee, float)
    staff = tenant1(engine)
    assert staff.get(pool.id).monthly_fee is None
    with pytest.raises(CrudValidationError):
        staff.list({"sort": "monthlyFee"})
    with pytest.raises(CrudValidationError):
        staff.list({"filters": {"monthlyFee": "900"}})
    staff.update(pool.id, {"name": "Fee pool 2", "cityId": 1, "monthlyFee": 1})
    assert finance.get(pool.id).monthly_fee == 900.0, "a caller without edit keeps the stored value"
    assert "monthlyFee" not in [f["name"] for f in staff.schema()["fields"]]
    fee = next(f for f in finance.schema()["fields"] if f["name"] == "monthlyFee")
    assert fee["readOnly"] is False


def test_soft_delete_restore_and_purge(engine, store):
    admin = engine.session(user("a", [*POOLS_ALL, "crud:pools:purge"], ["1"])).page(PoolModel)
    pool = admin.create({"name": "Old", "cityId": 1})
    admin.delete(pool.id)
    assert admin.list().total == 0
    assert admin.list_deleted().total == 1
    assert store.find("Pool", Predicate.true())[0]["deleted_by"] == "a"
    admin.restore(pool.id)
    assert admin.list().total == 1
    admin.delete(pool.id)
    admin.purge(pool.id)
    assert store.count("Pool", Predicate.true()) == 0


def test_a_city_still_used_by_a_pool_cant_be_deleted(engine):
    tenant1(engine).create({"name": "P", "cityId": 2})
    cities = engine.session(host()).page(CityModel)
    with pytest.raises(CrudConflictError):
        cities.delete(2)
    cities.delete(1)
    assert cities.list().total == 1


def test_schema_describes_columns_search_fields_lookups_and_permissions(engine):
    schema = engine.session(user("v", ["crud:pools:view", "crud:cities:view"], ["1"])).page(PoolModel).schema()
    assert schema["permissions"] == {"view": True, "create": False, "update": False, "delete": False,
                                     "restore": False, "purge": False}
    assert schema["softDelete"] is True
    fields = {f["name"]: f for f in schema["fields"]}
    assert fields["cityId"]["input"] == "select"
    assert fields["cityId"]["lookup"]["page"] == "cities"
    assert len(fields["cityId"]["lookup"]["options"]) == 2
    name = fields["name"]
    assert [name["required"], name["maxLength"], name["pattern"], name["unique"]] == [True, 100, "^[^<>]*$", True]
    assert schema["defaultSort"] == [{"name": "name", "dir": "asc"}]
    assert schema["rowActions"][0]["navigate"] == "/pools/{id}/schedule"
    assert "code" not in fields, "server-set values aren't form fields"
    assert fields["lengthMeters"]["default"] == 25
