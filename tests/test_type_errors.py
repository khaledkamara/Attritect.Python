"""Values of the wrong type come back in the same 400 as every other broken field."""

from __future__ import annotations

from typing import Annotated

import pytest

from attritect import (
    CrudEngine, CrudEngineOptions, CrudValidationError, EmptyWhen, Field, Lookup, Range, Required, RequiredWhen,
    Unique, crud_page,
)
from attritect.events import CrudPageEvents

from .conftest import NOW, user


@crud_page("groups")
class GroupModel:
    id: int = 0
    name: Annotated[str, Field(), Required()] = ""


@crud_page("members")
class MemberModel:
    id: int = 0
    group_id: Annotated[int, Field(), Required(), Lookup(GroupModel)] = 0
    name: Annotated[str, Field(), Required(), Unique(within="group_id")] = ""
    paid: Annotated[bool, Field()] = False
    fee: Annotated[float | None, Field(), Range(1, 100), RequiredWhen("paid", True), EmptyWhen("paid", False)] = None
    age: Annotated[int, Field(), Range(1, 120)] = 30


class MemberEvents(CrudPageEvents):
    calls = 0

    def on_validating(self, e):
        MemberEvents.calls += 1


@pytest.fixture
def s(store):
    engine = (CrudEngine(store, CrudEngineOptions(multi_tenancy=True), clock=lambda: NOW)
              .add_pages(GroupModel, MemberModel).add_events(MemberModel, MemberEvents()).verify())
    return engine.session(user("u1", ["crud:*"], ["1"]))


def errors(call) -> dict[str, list[str]]:
    with pytest.raises(CrudValidationError) as info:
        call()
    return info.value.errors


def test_a_null_lookup_and_a_rule_error_come_back_together(s):
    e = errors(lambda: s.page("members").create({"groupId": None, "name": "", "age": 500}))
    assert set(e) == {"groupId", "name", "age"}
    assert e["groupId"] == ["Group id is required."]


def test_every_wrong_type_comes_back_at_once(s):
    e = errors(lambda: s.page("members").create({"groupId": "x", "name": 5, "age": "old", "paid": "yes"}))
    assert set(e) == {"groupId", "name", "age", "paid"}


def test_a_wrong_type_field_gets_only_its_type_error(s):
    e = errors(lambda: s.page("members").create({"groupId": 1, "name": "A", "age": "old"}))
    assert e["age"] == ["Age must be a whole number."]


def test_a_rule_that_reads_a_wrong_type_field_is_skipped(s):
    # paid has the wrong type: the fee rules can't tell which applies, so fee gets no error of its own
    e = errors(lambda: s.page("members").create({"groupId": 1, "name": "A", "paid": "yes", "fee": 5}))
    assert set(e) == {"paid", "groupId"}  # groupId 1 doesn't exist yet: still checked


def test_the_validating_event_waits_for_typed_values(s, store):
    MemberEvents.calls = 0
    errors(lambda: s.page("members").create({"groupId": None, "name": "A"}))
    assert MemberEvents.calls == 0
    group = s.page("groups").create({"name": "G"})
    s.page("members").create({"groupId": group.id, "name": "A"})
    assert MemberEvents.calls == 1


def test_update_reports_them_together_too(s):
    group = s.page("groups").create({"name": "G"})
    member = s.page("members").create({"groupId": group.id, "name": "A"})
    e = errors(lambda: s.page("members").update(member.id, {"groupId": group.id, "name": "", "age": "old"}))
    assert set(e) == {"name", "age"}
    e = errors(lambda: s.page("members").validate({"groupId": None, "name": ""}))
    assert set(e) == {"groupId", "name"}
