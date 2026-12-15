"""Page models for the startup checks and the row-rule tests."""

from __future__ import annotations

from typing import Annotated

from attritect import (
    CrudPageEvents, Deleting, Field, Grid, Key, Listing, Lookup, Predicate, Required, ScopeBy, Search, ServerSet,
    crud_page,
)

# --- Broken page models, one per startup check. Each must fail with its CRUD0xx code.


class Thing:
    id: int = 0
    name: str = ""
    size: int = 0
    is_deleted: bool = False


@crud_page("t", entity=Thing)
class UnmappedProperty:
    id: int = 0
    colour: str = ""


@crud_page("t", entity=Thing)
class ContainsOnNumber:
    id: int = 0
    size: Annotated[int, Search("contains")] = 0


@crud_page("t", entity=Thing)
class BadOperator:
    id: int = 0
    size: Annotated[int, Search("near")] = 0


@crud_page("t", entity=Thing)
class NoKey:
    name: str = ""


@crud_page("u", entity=Thing)
class TwoKeys:
    id: Annotated[int, Key()] = 0
    name: Annotated[str, Key()] = ""


@crud_page("t", entity=Thing, default_sort="weight desc")
class BadSort:
    id: int = 0


@crud_page("same", entity=Thing)
class SameA:
    id: int = 0


@crud_page("same", entity=Thing)
class SameB:
    id: int = 0


@crud_page("o", entity=Thing, own_rows=True)
class OwnRowsWithoutCreatedBy:
    id: int = 0


@crud_page("s", entity=Thing)
class ServerSetField:
    id: int = 0
    name: Annotated[str, ServerSet(), Field()] = ""


class LooseThing:
    id: int = 0
    note: list[str] | None = None


@crud_page("l", entity=LooseThing)
class Untyped:
    id: int = 0


@crud_page("m", entity=Thing)
class WrongType:
    id: int = 0
    size: str = ""


@crud_page("d", entity=Thing)
class NoDefault:
    id: int = 0
    name: str


class NotAPage:
    pass


@crud_page("lk", entity=Thing)
class LookupToNothing:
    id: int = 0
    size: Annotated[int, Lookup(NotAPage), Field()] = 0


@crud_page("e", entity="Thing")
class EntityNotAClass:
    id: int = 0


@crud_page("ok", entity=Thing)
class Fine:
    id: int = 0
    name: Annotated[str, Search("contains"), Field()] = ""


# --- Row rules.


class Note:
    id: int = 0
    text: str = ""
    branch_id: int = 0
    created_by: str | None = None


@crud_page("notes", entity=Note, own_rows=True)
class NoteModel:
    id: int = 0
    text: Annotated[str, Grid(), Field(), Required()] = ""
    branch_id: Annotated[int, Grid(), Field()] = 0


@crud_page("branch-notes", entity=Note, scope_by=[ScopeBy("branch_id", "branch_id")])
class BranchNoteModel:
    id: int = 0
    text: Annotated[str, Grid(), Search("contains"), Field()] = ""
    branch_id: Annotated[int, Grid(), Field()] = 0


class BranchNoteEvents(CrudPageEvents):
    def on_listing(self, e: Listing) -> None:
        if e.query.filters.get("mine") is not None:
            e.add_filter(Predicate.eq("text", "b1"))
        e.accept_filter("mine")

    def on_deleting(self, e: Deleting) -> None:
        if e.model.text == "keep":
            e.cancel("This note is kept.")
