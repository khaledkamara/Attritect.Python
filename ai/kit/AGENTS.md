# AGENTS.md: working on an Attritect.Python project

This project is built on **Attritect.Python** (the `attritect` package), a marker-driven CRUD engine for Python 3.11+
(a port of Attritect for .NET) with no dependencies outside the standard library. Read this file before changing
code. It has everything a typical feature needs: you don't need to open the engine's source.

## How it works (30 seconds)

A **page** is one class decorated with `@crud_page`. Markers inside `typing.Annotated` describe the list (`Grid()`),
the filters (`Search()`), the writable fields (`Field()`) and the validation (`Required()`, `SafeText()`,
`Unique()`, ...). From those classes the engine serves the whole API at `/api/crud/{page}`: list with filters, sort
and paging, get, create, update, delete, schema and lookups. On every operation it enforces permissions (deny by
default), the tenant, lookups and validation, and answers 400 / 403 / 404 / 409 itself.

The entity (what is stored) is a plain class with annotated class attributes and defaults. The page model maps to it
**by attribute name**. With `SqliteStore(path)` the engine creates the SQLite tables from the entities: no
migrations, no SQL, no ORM.

Attributes are snake_case in Python; JSON, filters, sorts and error keys are **camelCase** (`weight_kg` is
`weightKg` on the wire). The engine converts both ways.

## Rules

**Do**

- One module per screen in `app/` holding its entity class, its `@crud_page` model and its events class.
- Annotate every attribute and give it a default: `name: str = ""`, `limit: int | None = None`.
  Types: `str`, `int`, `float`, `bool`, `datetime`, or an `Enum`; `| None` for optional.
- Use an `Enum` with string values for a fixed set (`class Access(Enum): FREE = "Free"; PAID = "Paid"`). The API takes
  and returns the value, anything else is a 400 on that field, and in events the attribute is the enum member.
- Put `Field()` on every writable attribute. Only `Field()` attributes are ever written from a request.
- Keep the template's `app/main.py` server and sign-in. Change only the screens and the registration in
  `engine()`.
- Run `python -m pytest -q` once when the change is written, and again only to confirm a fix.

**Don't** (the engine already does it, and tested)

- Don't write routing, request parsing, list/filter/sort/paging code, SQL, a repository or a service for CRUD.
- Don't add tenant filters, tenant stamping or permission checks to pages or events. An `id` or `tenantId` in a
  request body is already ignored; don't strip it yourself.
- Don't check that a lookup id exists or belongs to the tenant: the engine answers 400 on that field.
- Don't check "is it still used" before a delete: the engine answers 409 when lookups point to the row.
- Don't put `Field()` on the key or the tenant attribute (CRUD022).

## Page model reference

```python
# app/products.py
from __future__ import annotations

from enum import Enum
from typing import Annotated

from attritect import (EmptyWhen, Field, Grid, Lookup, Range, Required, RequiredWhen, SafeText, Search,
                       SetOnCreate, Unique, crud_page)

from .brands import BrandModel


class Kind(Enum):
    PHYSICAL = "Physical"
    DIGITAL = "Digital"


class State(Enum):
    DRAFT = "Draft"
    LISTED = "Listed"


class Product:                              # what is stored (table "Product")
    id: int = 0
    tenant_id: int | None = None            # has tenant_id => a tenant page (multi_tenancy=True in engine())
    name: str = ""
    brand_id: int = 0
    kind: Kind = Kind.PHYSICAL
    weight_kg: float | None = None
    state: State = State.DRAFT
    reorder_level: int = 5                  # the default is the value for new rows


@crud_page("products", entity=Product, title="Products", default_sort="name")
class ProductModel:                         # what the screen is
    id: int = 0                             # the key: "id", or mark one attribute Key()
    tenant_id: int | None = None            # in responses; set by the engine; never Field()
    name: Annotated[str, Grid(sortable=True), Search("contains"), Field(), Required(), SafeText(200), Unique()] = ""
    brand_id: Annotated[int, Grid(), Search(), Field(label="Brand"), Required(), Lookup(BrandModel)] = 0
    kind: Annotated[Kind, Grid(), Search(), Field()] = Kind.PHYSICAL
    # required for a physical product, not allowed for a digital one (400 on weightKg either way)
    weight_kg: Annotated[float | None, Grid(), Field(), Range(0.01, 1000),
                         RequiredWhen("kind", "Physical"), EmptyWhen("kind", "Digital")] = None
    # every new product starts as Draft, whatever the request says; editable on update
    state: Annotated[State, Grid(), Search(), Field(), SetOnCreate(State.DRAFT)] = State.DRAFT
    reorder_level: Annotated[int, Grid(), Field(), Range(0, 10000)] = 5
```

| Marker | Meaning |
|---|---|
| `@crud_page(id, entity=, title=, default_sort=, tenancy=)` | A page at `/api/crud/{id}`. `tenancy`: `"auto"` (tenant when the entity has `tenant_id`), `"tenant"`, `"shared"`, `"sharedWithTenantRows"` |
| `Grid(sortable=True)` | Returned in lists; `sortable` allows `sort=field:asc` |
| `Search(op)` | Allows `f.{field}=value`. `"contains"`, `"startsWith"` (text), `"eq"` (the default), `"between"` (`f.x.from`, `f.x.to`), `"in"` |
| `Field(label=)` | Writable on create and update |
| `Required()`, `MaxLength(n)`, `MinLength(n)`, `Range(min, max)`, `Pattern(r"regex", "message")`, `Email()` | Validation; all errors come back together as one 400 keyed by field. Each takes an optional `message=` |
| `SafeText(n)` | Max length n and no `<` or `>`, for free text |
| `Unique()` | Unique within the tenant (`Unique(per_tenant=False)`: across all tenants) |
| `Unique(within="course_id", when=("status", "Pending", "Active"), message=)` | Unique per value of another property, counting and checking only rows whose `status` is one of the values (one open enrollment per email per course) |
| `RequiredWhen("access", "Paid")`, `EmptyWhen("access", "Free")` | Required, or must be empty, while another property has one of the values. Prefer them to an event |
| `SetOnCreate(value)` | New rows get the value whatever the request sends (status Draft). With `Field()` it's editable on update |
| `Lookup(OtherModel)` | A foreign key to another page; checked inside the tenant |
| `ServerSet()` | Returned but never written from a request (no `Field()`); set it in an event |
| `Restricted(name)`, `own_rows=True`, `scope_by=[ScopeBy(attr, claim)]`, `row_actions=[RowAction(id)]` | Field permissions; the last three are `@crud_page` arguments |

All markers of one attribute go in the same `Annotated[...]`. Text filters ignore case when `engine()` sets
`case_insensitive_text=True` (it does in the template). A master-detail child is a page with a `Lookup` to the parent
and `Search()` on it: the parent's children are `GET /api/crud/{child}?f.parentId=5`. A required `int` lookup sent
as `null` answers "is required"; left out or `0` answers "isn't a valid choice". Both are a 400 on it.

## Business rules: page events

```python
from attritect import CrudPageEvents, CrudStore, Creating, Email, Predicate, Validating


class ProductEvents(CrudPageEvents):
    def __init__(self, store: CrudStore) -> None:
        self.store = store

    # Runs on create and update, after the marker checks. e.is_new tells which; e.id is the row's id on update.
    # Use markers first (RequiredWhen, EmptyWhen, SetOnCreate, Unique(within=, when=)); events are for the rest.
    def on_validating(self, e: Validating) -> None:
        m: ProductModel = e.model
        # A rule that reads another page: e.id is already inside the caller's tenant, so its children are too.
        if not e.is_new and m.state is State.LISTED and self.store.count("Review", Predicate.eq("product_id", e.id)) == 0:
            e.add_error("state", "A product can't be listed until it has a review.")


class ReviewEvents(CrudPageEvents):
    def __init__(self, store: CrudStore) -> None:
        self.store = store

    # A value the server decides from another row: on_creating runs after the lookup check, so product_id is a row
    # of the caller's tenant. (A fixed value needs no event: SetOnCreate.)
    def on_creating(self, e: Creating) -> None:
        products = self.store.find("Product", Predicate.eq("id", e.model.product_id), take=1)
        digital = bool(products) and products[0]["kind"] is Kind.DIGITAL
        e.model.state = ReviewState.OPEN if digital else ReviewState.PENDING


@crud_page("reviews", entity=Review, title="Reviews")
class ReviewModel:
    id: int = 0
    tenant_id: int | None = None
    product_id: Annotated[int, Grid(), Search(), Field(), Required(), Lookup(ProductModel)] = 0
    # one open review per email per product: no event needed
    email: Annotated[str, Grid(), Search(), Field(), Required(), Email(),
                     Unique(within="product_id", when=("state", "Open", "Pending"),
                            message="This email already has an open review.")] = ""
    state: Annotated[ReviewState, Grid(), Search(), Field()] = ReviewState.PENDING
```

- `e.add_error(field, message)` in any "before" event (`on_validating`, `on_creating`, `on_updating`,
  `on_deleting`) makes a 400 keyed by that field (the Python or the JSON name; the answer uses the JSON name).
  `e.cancel(reason)` stops the operation: 403 on reads, 409 on writes.
- `e.model` is the page model after the request's `Field()` values were applied, with real types (enum members,
  `datetime`). Changes to it in `on_creating` / `on_updating` are saved. `Updating` also has `e.original`.
- `self.store` reads tables by **entity class name** (`"Review"`) and entity attribute names (snake_case); rows are
  dicts with typed values (enum members, `datetime`). It does **not** filter by tenant: start from an id the engine
  has already checked (`e.id`, a `Lookup` value in `on_creating` / `on_updating`).
  `find(table, where, order_by=None, skip=0, take=None)`, `count(table, where)`.
  `Predicate.compare(field, op, value, ignore_case=False)` ops: `eq ne gt gte lt lte contains startsWith in isNull`;
  `Predicate.eq(field, value)`, `Predicate.in_(field, [...])`, `Predicate.and_(...)`, `Predicate.or_(...)`,
  `Predicate.not_(p)` (`None` items are skipped).
- Register pages and events in `engine()` (`app/main.py`):

```python
def engine(store: CrudStore | None = None) -> CrudEngine:
    store = store or SqliteStore(os.environ.get("DB_PATH", "app.sqlite"))
    return (CrudEngine(store, CrudEngineOptions(multi_tenancy=True, case_insensitive_text=True))
            .add_pages(BrandModel, ProductModel, ReviewModel)
            .add_events(ProductModel, ProductEvents(store))
            .add_events(ReviewModel, ReviewEvents(store))
            .verify())                       # checks every page at startup (CRUDxxx errors below)
```

## Tests

Test the rules through a session: it runs the same pipeline as the HTTP API (permissions, tenant, validation,
events) and is faster to write. Use a fresh in-memory SQLite database per test. Keep one small HTTP test for the
sign-in headers if you want one (`handle(session, "GET", "/products", parse_query("f.name=x"), None)` from
`attritect.http` returns `(status, body)`).

```python
# tests/test_products.py
import pytest

from attritect import CrudNotFoundError, CrudUser, CrudValidationError, SqliteStore, TenantContext
from app.main import engine as build


@pytest.fixture
def engine():
    return build(SqliteStore(":memory:"))


def as_tenant(engine, tenant: int, permissions=("crud:*",)):
    user = CrudUser(f"u{tenant}", (), {"permission": list(permissions), "tenant": [str(tenant)]})
    return engine.session(user, TenantContext.resolve(user, None))


def test_a_digital_product_cant_have_a_weight(engine):
    a = as_tenant(engine, 1)
    brand = a.page("brands").create({"name": "Acme"})
    with pytest.raises(CrudValidationError) as error:
        a.page("products").create({"name": "E-book", "brandId": brand.id, "kind": "Digital", "weightKg": 1})
    assert "weightKg" in error.value.errors


def test_another_tenant_cant_read_the_row(engine):
    brand = as_tenant(engine, 1).page("brands").create({"name": "Acme"})
    with pytest.raises(CrudNotFoundError):
        as_tenant(engine, 2).page("brands").get(brand.id)
```

Service methods (`session.page("id")` or `session.page(Model)`): `list({"filters": {"name": "x"}, "sort":
"name:desc", "page": 1, "size": 20})` returns `.items` (page models) and `.total`; `get(id)`, `create(body)`,
`update(id, body)`, `delete(id)`. Bodies use the JSON (camelCase) names and values, like a request. Errors:
`CrudValidationError` (400, `.errors` by JSON field name), `CrudForbiddenError` (403), `CrudNotFoundError` (404),
`CrudConflictError` (409).

## When verify() stops with CRUDxxx

| Code | Usual fix |
|---|---|
| CRUD001 | Add `entity=X` to `@crud_page` |
| CRUD002 | Give the model one key: `id`, or one `Key()` |
| CRUD003 | The attribute isn't on the entity: fix the name |
| CRUD004 | `contains` / `startsWith` work on text only: use `eq`, `between` or `in` |
| CRUD006 | `default_sort` names an attribute that isn't on the page |
| CRUD008 | `Lookup` points to a class that isn't a registered page: add it to `add_pages` |
| CRUD009 | The class needs a constructor that takes no arguments |
| CRUD018 | `ServerSet()` goes without `Field()` |
| CRUD020 | Annotate the attribute with a supported type, the same kind on the model and the entity |
| CRUD021 | The entity needs `tenant_id`, or set `multi_tenancy=True` |
| CRUD022 | Remove `Field()` from `tenant_id` |
| CRUD023 | A lookup's type differs from the target page's key type |
| CRUD024 | Give the attribute a default value (`= None` for optional ones) |
| CRUD025 | `RequiredWhen` / `EmptyWhen` / `Unique(within=, when=)` names a property that isn't on the page, or a value it can't hold |
| CRUD026 | `SetOnCreate` has a value the property's type can't hold |

`python -m attritect.check app.main:engine` runs the same checks without starting the server.
