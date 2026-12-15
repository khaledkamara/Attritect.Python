"""RequiredWhen, EmptyWhen, SetOnCreate and Unique(within=, when=), on both stores."""

from __future__ import annotations

from enum import Enum
from typing import Annotated

import pytest

from attritect import (
    CrudEngine, CrudEngineOptions, CrudValidationError, EmptyWhen, Field, Grid, Lookup, PageDefinitionError, Pattern,
    Required, RequiredWhen, SetOnCreate, Unique, crud_page,
)
from attritect.http import user_from_headers

from .conftest import user


class Access(Enum):
    FREE = "Free"
    PAID = "Paid"


class Status(Enum):
    DRAFT = "Draft"
    PUBLISHED = "Published"


class State(Enum):
    PENDING = "Pending"
    ACTIVE = "Active"
    REJECTED = "Rejected"


class Course:
    id: int = 0
    tenant_id: int | None = None
    title: str = ""
    access: Access = Access.FREE
    price: float | None = None
    currency: str | None = None
    status: Status = Status.DRAFT
    code: str = ""


@crud_page("courses", entity=Course)
class CourseModel:
    id: int = 0
    tenant_id: int | None = None
    title: Annotated[str, Grid(), Field(), Required()] = ""
    access: Annotated[Access, Grid(), Field()] = Access.FREE
    price: Annotated[float | None, Field(), RequiredWhen("access", "Paid"), EmptyWhen("access", Access.FREE)] = None
    currency: Annotated[str | None, Field(), Pattern(r"[A-Z]{3}"), RequiredWhen("access", Access.PAID),
                        EmptyWhen("access", "Free", message="A free course has no currency.")] = None
    status: Annotated[Status, Grid(), Field(), SetOnCreate(Status.DRAFT)] = Status.DRAFT
    code: Annotated[str, Grid(), SetOnCreate("NEW")] = ""


class Enrollment:
    id: int = 0
    tenant_id: int | None = None
    course_id: int = 0
    email: str = ""
    state: State = State.PENDING


@crud_page("enrollments", entity=Enrollment)
class EnrollmentModel:
    id: int = 0
    tenant_id: int | None = None
    course_id: Annotated[int, Field(), Required(), Lookup(CourseModel)] = 0
    email: Annotated[str, Field(), Required(), Unique(within="course_id", when=("state", "Pending", "Active"),
                                                      message="This email already has an open enrollment.")] = ""
    state: Annotated[State, Field()] = State.PENDING


@pytest.fixture
def s(store):
    engine = (CrudEngine(store, CrudEngineOptions(multi_tenancy=True, case_insensitive_text=True))
              .add_pages(CourseModel, EnrollmentModel).verify())
    return lambda tenant=1: engine.session(user(f"u{tenant}", ["crud:*"], [str(tenant)]))


def errors(action) -> dict[str, list[str]]:
    with pytest.raises(CrudValidationError) as error:
        action()
    return error.value.errors


def test_required_when_and_empty_when(s):
    courses = s().page("courses")
    assert errors(lambda: courses.create({"title": "A", "access": "Paid"})) == {
        "price": ["Price is required when Access is Paid."], "currency": ["Currency is required when Access is Paid."]}
    assert errors(lambda: courses.create({"title": "A", "access": "Free", "price": 5, "currency": "USD"})) == {
        "price": ["Price must be empty when Access is Free."], "currency": ["A free course has no currency."]}
    assert errors(lambda: courses.create({"title": "A", "access": "Paid", "price": 5, "currency": "usd"})) == {
        "currency": ["Currency isn't in the right format."]}
    assert courses.create({"title": "A", "access": "Paid", "price": 5, "currency": "USD"}).price == 5
    assert courses.create({"title": "B", "currency": ""}).currency == ""  # blank counts as empty


def test_set_on_create_ignores_the_request_then_the_field_is_editable(s):
    courses = s().page("courses")
    course = courses.create({"title": "A", "status": "Published", "code": "X"})
    assert (course.status, course.code) == (Status.DRAFT, "NEW")
    updated = courses.update(course.id, {"title": "A", "status": "Published", "code": "Y"})
    assert (updated.status, updated.code) == (Status.PUBLISHED, "NEW")  # code has no Field(): server-set


def test_unique_within_and_when(s):
    a = s(1)
    c1, c2 = (a.page("courses").create({"title": t}) for t in ("A", "B"))
    enrollments = a.page("enrollments")
    first = enrollments.create({"courseId": c1.id, "email": "x@y.com"})
    assert errors(lambda: enrollments.create({"courseId": c1.id, "email": "X@y.com", "state": "Active"})) == {
        "email": ["This email already has an open enrollment."]}
    enrollments.create({"courseId": c2.id, "email": "x@y.com"})                      # another course
    enrollments.create({"courseId": c1.id, "email": "x@y.com", "state": "Rejected"})  # doesn't apply
    enrollments.update(first.id, {"courseId": c1.id, "email": "x@y.com", "state": "Active"})  # itself
    enrollments.update(first.id, {"courseId": c1.id, "email": "x@y.com", "state": "Rejected"})
    enrollments.create({"courseId": c1.id, "email": "x@y.com"})                      # the old one is closed now
    c3 = s(2).page("courses").create({"title": "A"})
    s(2).page("enrollments").create({"courseId": c3.id, "email": "x@y.com"})         # another tenant


def page_with(marks: list) -> type:
    """A page whose price carries the given markers (annotations built here, not from text)."""
    entity = type("Row", (), {"__annotations__": {"id": int, "access": Access, "price": float | None},
                              "id": 0, "access": Access.FREE, "price": None})
    model = type("RowModel", (), {
        "__annotations__": {"id": int, "access": Annotated[Access, Field()],
                            "price": Annotated[(float | None, Field(), *marks)]},
        "id": 0, "access": Access.FREE, "price": None})
    return crud_page("rows", entity=entity)(model)


@pytest.mark.parametrize("marks, code", [
    ([RequiredWhen("kind", "Paid")], "CRUD025"),
    ([EmptyWhen("access", "Gold")], "CRUD025"),
    ([RequiredWhen("access")], "CRUD025"),
    ([Unique(when=("nope", 1))], "CRUD025"),
    ([Unique(within="nope")], "CRUD025"),
    ([SetOnCreate("abc")], "CRUD026"),
])
def test_marker_checks(store, marks, code):
    with pytest.raises(PageDefinitionError) as error:
        CrudEngine(store).add_pages(page_with(marks))
    assert error.value.code == code


def test_demo_sign_in_ignores_roles_unless_trusted():
    environ = {"HTTP_X_USER": "eve", "HTTP_X_ROLES": "host", "HTTP_X_TENANTS": "1"}
    assert user_from_headers(environ).roles == ()
    assert user_from_headers(environ, trust_roles=True).roles == ("host",)
