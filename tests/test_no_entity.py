"""Pages with no entity class: the stored class comes from the page model, on both stores."""

from __future__ import annotations

from typing import Annotated

import pytest

from attritect import (
    CrudConflictError, CrudEngine, CrudEngineOptions, CrudNotFoundError, Field, Grid, Lookup, Predicate, Required,
    Search, crud_page,
)

from .conftest import NOW, user


@crud_page("teachers")
class TeacherModel:
    id: int = 0
    name: Annotated[str, Grid(), Field(), Required()] = ""


@crud_page("classes", delete="soft", own_rows=True)
class ClassModel:
    id: int = 0
    title: Annotated[str, Grid(), Field(), Required()] = ""
    teacher_id: Annotated[int | None, Grid(), Search(), Field(), Lookup(TeacherModel)] = None


@crud_page("levels", tenancy="shared", table="Level")
class LevelPage:
    id: int = 0
    name: Annotated[str, Grid(), Field(), Required()] = ""


@pytest.fixture
def engine(store) -> CrudEngine:
    return (CrudEngine(store, CrudEngineOptions(multi_tenancy=True), clock=lambda: NOW)
            .add_pages(TeacherModel, ClassModel, LevelPage).verify())


def as_(engine, tenant=1, name=None, extra=()):
    return engine.session(user(name or f"u{tenant}", ["crud:*", *extra], [str(tenant)]))


def test_the_stored_class_is_the_model_plus_tenant_and_audit_columns(engine, store):
    teacher = as_(engine).page("teachers").create({"name": "Mona"})
    page = engine.registry.get("teachers")
    assert page.table == "Teacher" and page.tenant_property == "tenant_id"
    assert set(page.columns) >= {"id", "name", "tenant_id", "created_at", "created_by", "modified_at"}
    row = store.find("Teacher", Predicate.eq("id", teacher.id))[0]
    assert (row["tenant_id"], row["created_by"], row["created_at"]) == (1, "u1", NOW)


def test_tenants_stay_apart(engine):
    mona = as_(engine, 1).page("teachers").create({"name": "Mona"})
    as_(engine, 2).page("teachers").create({"name": "Sara"})
    assert [t.name for t in as_(engine, 2).page("teachers").list().items] == ["Sara"]
    with pytest.raises(CrudNotFoundError):
        as_(engine, 2).page("teachers").get(mona.id)


def test_lookups_soft_delete_and_own_rows(engine):
    s = as_(engine)
    mona = s.page("teachers").create({"name": "Mona"})
    cls = s.page("classes").create({"title": "Math", "teacherId": mona.id})
    with pytest.raises(CrudConflictError):
        s.page("teachers").delete(mona.id)  # still referenced
    other = as_(engine, 1, name="u9")
    assert other.page("classes").list().total == 0  # own rows: u9 didn't create it
    s.page("classes").delete(cls.id)
    assert s.page("classes").list().total == 0
    assert [c.title for c in s.page("classes").list_deleted().items] == ["Math"]
    assert s.page("classes").restore(cls.id).title == "Math"


def test_shared_pages_have_no_tenant_column_and_keep_their_table(engine):
    page = engine.registry.get("levels")
    assert page.table == "Level" and page.tenant_property is None and "tenant_id" not in page.columns


def test_row_rules_can_name_the_model(engine, store):
    for name in ("Mona", "Hidden"):
        as_(engine).page("teachers").create({"name": name})
    ruled = (CrudEngine(store, CrudEngineOptions(multi_tenancy=True))
             .add_pages(TeacherModel, ClassModel, LevelPage)
             .add_row_rule(TeacherModel, lambda ctx: Predicate.compare("name", "ne", "Hidden"))
             .verify())
    assert [t.name for t in as_(ruled).page("teachers").list().items] == ["Mona"]
