"""Row rules (own_rows, ScopeBy, custom), events and behaviors."""

from __future__ import annotations

import pytest

from attritect import (
    CrudConflictError, CrudEngine, CrudForbiddenError, CrudNotFoundError, InMemoryStore, Predicate, SqliteStore,
)

from .conftest import user
from .fixtures import BranchNoteEvents, BranchNoteModel, Note, NoteModel

ALL = ["crud:notes:*", "crud:branch-notes:*"]


@pytest.fixture(params=["memory", "sqlite"])
def app(request: pytest.FixtureRequest) -> CrudEngine:
    store = InMemoryStore() if request.param == "memory" else SqliteStore(":memory:")
    return CrudEngine(store).add_pages(NoteModel, BranchNoteModel)


def texts(result) -> list[str]:
    return [n.text for n in result.items]


def test_own_rows_users_see_only_their_rows_unless_they_have_all(app):
    a = app.session(user("a", ALL)).page(NoteModel)
    b = app.session(user("b", ALL)).page(NoteModel)
    note = a.create({"text": "mine", "branchId": 1})
    assert b.list().total == 0
    with pytest.raises(CrudNotFoundError):
        b.get(note.id)
    assert app.session(user("boss", [*ALL, "crud:notes:all"])).page(NoteModel).list().total == 1


def test_scope_by_rows_follow_the_claim_and_new_rows_must_stay_inside(app):
    seeder = app.session(user("s", [*ALL, "crud:branch-notes:all"])).page(BranchNoteModel)
    for branch in (1, 2, 3):
        seeder.create({"text": f"b{branch}", "branchId": branch})
    clerk = app.session(user("c", ALL, branch_id=["1,3"])).page(BranchNoteModel)
    assert texts(clerk.list()) == ["b1", "b3"]
    with pytest.raises(CrudForbiddenError):
        clerk.create({"text": "x", "branchId": 2})
    assert app.session(user("n", ALL)).page(BranchNoteModel).list().total == 0, "no claim values: no rows"


def test_custom_row_rules_apply_to_every_page_over_the_entity(app):
    app.add_row_rule(Note, lambda c: Predicate.compare("text", "startsWith", "public") if c.user.id == "intern" else None)
    seeder = app.session(user("s", [*ALL, "crud:branch-notes:all"])).page(BranchNoteModel)
    seeder.create({"text": "public notice", "branchId": 1})
    seeder.create({"text": "secret", "branchId": 1})
    intern = app.session(user("intern", ALL, branch_id=["1"])).page(BranchNoteModel)
    assert texts(intern.list()) == ["public notice"]


def test_events_filter_lists_cancel_deletes_and_behaviors_wrap_every_call(app):
    calls: list[str] = []

    def record(operation, next):
        calls.append(f"{operation.page}.{operation.name}")
        return next()

    app.add_events(BranchNoteModel, BranchNoteEvents()).use(record)
    s = app.session(user("s", [*ALL, "crud:branch-notes:all"])).page(BranchNoteModel)
    keep = s.create({"text": "keep", "branchId": 1})
    s.create({"text": "b1", "branchId": 1})
    assert texts(s.list({"filters": {"mine": "1"}})) == ["b1"]
    with pytest.raises(CrudConflictError, match="This note is kept."):
        s.delete(keep.id)
    assert calls == ["branch-notes.create", "branch-notes.create", "branch-notes.list", "branch-notes.delete"]
