# Attritect.Python

A Python port of the page model pattern from [Attritect](https://github.com/khaledkamara/Attritect):
each CRUD screen is one decorated class, and one generic engine runs every screen, with permissions, tenant
isolation, row rules, validation and soft delete enforced in one place.

```python
@crud_page("pools", entity=Pool, title="Pools", item_title="Pool", default_sort="name")
class PoolModel:
    id: int = 0

    name: Annotated[str, Grid(sortable=True), Search("contains"), Field(),
                    Required(), SafeText(100), Unique()] = ""

    length_meters: Annotated[int, Grid(title="Length (m)", sortable=True), Search("between"), Field(),
                             Range(10, 100)] = 25

    kind: Annotated[PoolKind, Grid(), Search(), Field()] = PoolKind.PUBLIC   # an Enum: a choice list

    city_id: Annotated[int, Grid(title="City"), Field(label="City"), Required(),
                       Lookup(CityModel, preload=True)] = 0

    monthly_fee: Annotated[float | None, Grid(), Field(), Restricted("fees")] = None
```

```python
engine = (CrudEngine(SqliteStore("app.sqlite"), CrudEngineOptions(multi_tenancy=True))
          .add_pages(CityModel, PoolModel)
          .add_events(PoolModel, PoolEvents())
          .verify())

pools = engine.session(user).page(PoolModel)               # one session per request
pools.list({"filters": {"name": "smo"}, "sort": "name:asc", "page": 1, "size": 20})
pools.create({"name": "Smouha", "cityId": 1})
pools.schema()                                              # JSON any UI can render
```

Attributes are snake_case in Python and camelCase in JSON, as C# properties are PascalCase in code and camelCase in
JSON: `length_meters` is `lengthMeters` in request bodies, responses, filters, sorts and error keys. Input accepts
either name. Set `CrudEngineOptions(json_names="python")` to keep the Python names in JSON.

The same routes as the C# library, through `wsgi_app()` (any WSGI server: the standard library's `wsgiref`,
gunicorn, waitress) or the framework-agnostic `handle()` for Flask, Django or FastAPI views:

```
GET    /api/crud/pools?f.name=smo&sort=name:asc&page=1&size=20
GET    /api/crud/pools/5            POST /api/crud/pools        PUT /api/crud/pools/5     DELETE /api/crud/pools/5
GET    /api/crud/pools/schema       GET  /api/crud/pools/lookup GET /api/crud/pools/deleted
GET    /api/crud/pools/unique       POST /api/crud/pools/5/restore    DELETE /api/crud/pools/5/purge
```

## Rules across fields

Three markers cover rules that otherwise need an event (they're new in the ports and not in the C# library yet):

```python
price: Annotated[float | None, Field(), RequiredWhen("access", "Paid"), EmptyWhen("access", "Free")] = None
status: Annotated[Status, Field(), SetOnCreate(Status.DRAFT)] = Status.DRAFT      # new rows start as Draft
email: Annotated[str, Field(), Unique(within="course_id", when=("state", "Pending", "Active"))] = ""
```

- `RequiredWhen(field, *values)` / `EmptyWhen(field, *values)`: required, or must be empty, while another property has
  one of the values. Errors are keyed by this property and come back with the other rules in one 400.
- `SetOnCreate(value)`: every new row gets the value, whatever the request sends. With `Field()` the property is still
  editable on update; without it, it's server-set.
- `Unique(within=..., when=(field, *values), message=...)`: unique per value of `within`, counting only rows (and
  checking only rows) whose `field` has one of the values: one open enrollment per email per course.

Each takes `message=`. A marker that names a missing property or a value its type can't hold fails at startup
(CRUD025, CRUD026).

## Pages with no entity class

`entity=` is optional. Leave it out and the engine stores the page model's own attributes (markers dropped) in a table
named after the model without "Model" (`CourseModel` -> `Course`, or `table=`), adding the tenant column when
multi-tenancy is on and the page isn't shared, the soft-delete flag when `delete="soft"`, and the audit columns. Row
rules can then be registered on the model class. Write an entity class when the table holds columns the screen
doesn't show. New in the ports.

```python
@crud_page("courses")                    # table "Course": id, title, tenant_id, created_at, created_by, ...
class CourseModel:
    id: int = 0
    title: Annotated[str, Grid(), Field(), Required()] = ""
```

## Run it

Needs Python 3.11 or later (tested on 3.11 and 3.13). No runtime dependencies: the engine, the SQLite store and the
HTTP server use only the standard library. pytest is the only test dependency.

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"
pytest                                      # 105 tests; the engine tests run twice, on InMemoryStore and on SQLite
attritect-check examples.pools.app:engine   # the startup checks on the sample pages, as a CI step
python -m examples.pools.app                # the sample API on http://localhost:3000/api/crud/pools
```

The sample server keeps its data in `pools.sqlite` (created on first run) and reads the caller from plain headers
(demo only). The demo sign-in ignores `X-Roles` unless you pass `trust_roles=True`, because the host role can enter
any tenant:

```bash
curl -H "X-User: khaled" -H "X-Permissions: crud:pools:*,crud:cities:view" -H "X-Tenants: 1" \
     http://localhost:3000/api/crud/pools/schema
```

In your own app, point `attritect-check` at your engine (`attritect-check myapp.crud:engine`; an engine or a function
that returns one) and run it in CI.

## How the C# concepts map

| C# (Attritect) | Python (this port) |
|---|---|
| Attributes (`[Grid]`, `[Field]`, `[Search]`, `[Unique]`, `[Lookup]`, `[Restricted]`, `[ServerSet]`, `[Filter]`, `[Key]`) | Markers with the same names inside `typing.Annotated`: `name: Annotated[str, Grid(), Field()] = ""` |
| `[CrudPage]`, `[OwnRows]`, `[ScopeBy]`, `[RowAction]` | `@crud_page(...)` with `own_rows=True`, `scope_by=[ScopeBy(...)]`, `row_actions=[RowAction(...)]` |
| DataAnnotations (`[Required]`, `[MaxLength]`, `[Range]`, `[SafeText]`, ...) | `Required()`, `MaxLength()`, `MinLength()`, `Range()`, `SafeText()`, `Pattern()`, `Email()` |
| Reflection over CLR property types | Type hints: `str`, `int`, `float`, `bool`, `datetime` and `Enum`, nullable with `\| None` |
| Enums as choices | `Enum` classes become choice lists in the schema; the API takes and returns the member's value |
| `typeof(CityModel)` in `[Lookup]` | `Lookup(CityModel)` (or the page id, `Lookup("cities")`) |
| `CrudService<TModel, TEntity>` | `CrudService`, one class for every page |
| DI scope per request (`ICrudUser`, `ITenantContext`, `CrudAccess`) | `engine.session(user, tenant)` |
| `ClaimsPermissionProvider`, deny by default, `crud:{page}:{action}`, `crud:{page}:*`, `crud:*`, host role, explicit purge | `ClaimsPermissionProvider`, same rules and claim strings |
| `HttpTenantContext` (forged tenant = 403) | `TenantContext.resolve(user, requested)` |
| Tenancy `Auto`, `Tenant`, `Shared`, `SharedWithTenantRows` | `"auto"`, `"tenant"`, `"shared"`, `"sharedWithTenantRows"`, same read and write scopes |
| `ICrudRowRule<TEntity>` (expression) | `engine.add_row_rule(Entity, lambda c: Predicate...)` |
| LINQ expression trees translated to SQL by EF Core | A small filter tree (`Predicate`) that each store translates; `SqliteStore.where()` shows the parameterized SQL |
| `ICrudStore` / Attritect.EntityFrameworkCore | `CrudStore` protocol; `InMemoryStore` and `SqliteStore` included |
| `CrudPageEvents<TModel>` (`OnCreatingAsync`, `Cancel`, `AddError`, `AddFilter`) | `CrudPageEvents` (`on_creating`, `cancel`, `add_error`, `add_filter`, `accept_filter`) |
| `ICrudBehavior<TModel>` | `engine.use(lambda operation, next: next())`, or a `CrudBehavior` with `around()` |
| `PageSchema` | `service.schema()`, same sections (columns, search, fields, lookups, permissions, row actions, default sort) |
| Roslyn analyzers CRUD001 to CRUD019 | The same checks with the same codes, run when a page is added, plus CRUD025 and CRUD026 for the new markers; `attritect-check` runs them in CI |

## What differs from C#

- **Build-time checks run at startup.** Python has no analyzers, so the CRUD0xx rules raise `PageDefinitionError`
  when the engine starts, and `attritect-check` runs them in CI. There are no code fixes.
- **Every property needs a type and a default.** An entity or model attribute with an unsupported type, or a model
  type that differs from the entity's, fails with CRUD020; one without a default fails with CRUD024. Both are new in
  this port. Entities and models are plain classes (dataclasses work too) whose constructor takes no arguments.
- **Wrong-type values join the other errors.** A value of the wrong type (`null` for a required number, text for a
  date) comes back in the same 400 as the rule errors of the other fields. The rules that read that field and the
  `on_validating` event wait until every value has its type.
- **Synchronous.** The engine has no async calls. Call it from a thread pool in an async framework.
- **Permissions are checked in the service by default.** In C# the HTTP controllers check them and the service
  check is opt-in (`EnforcePermissionsInService`). Here `enforce_permissions_in_service` defaults to True.
- **Text search is case-sensitive by default.** Set `case_insensitive_text=True` (the sample does) or
  `Search("contains", case="insensitive")`. On SQLite, case-insensitive and Arabic search run through two Python
  functions that `SqliteStore` registers.
- **Delete checks references on every delete.** C# leaves hard deletes to the database's foreign keys; this port
  checks `Lookup` references itself.
- **SQLite only.** `SqliteStore` creates tables from the entities. Other databases need a store of their own: the
  `CrudStore` protocol is six methods.
- **Not ported yet:** `[Parent]` master-detail pages, `[Computed]` values, read models (`ReadEntity`),
  localization and Arabic digits, `CrudUnitOfWork` transactions, per-tenant databases and the Permissions package
  (roles stored in the database).

## AI kit

`ai/kit/AGENTS.md` (and `CLAUDE.md`, which imports it) teaches an AI coding assistant to write pages, events and
tests the Attritect way without reading the engine first. Copy both to your project's root; see `ai/README.md`.

In a benchmark (an online academy API with five pages, tenants and business rules, built three times each from the
same prompt), the assistant with Attritect.Python and this kit wrote 184 lines of app code against 583 in plain Python,
in 1.8 minutes against 4.3, and passed all 32 black-box API checks every time.

## Layout

```
src/attritect/attributes.py   the page markers, @crud_page and the validation rules
src/attritect/metadata.py     page metadata and the startup checks (CRUD0xx)
src/attritect/security.py     users, tenants, permissions, field and row access
src/attritect/engine.py       CrudEngine, CrudSession and CrudService, which runs every page
src/attritect/predicate.py    the filter tree, Arabic normalization, in-memory evaluation
src/attritect/store.py        the CrudStore protocol and InMemoryStore
src/attritect/sqlite.py       SqliteStore
src/attritect/events.py       page events and behaviors
src/attritect/schema.py       the JSON page schema
src/attritect/http.py         the HTTP API: handle(), wsgi_app(), serve()
src/attritect/check.py        attritect-check, the startup checks as a CI step
ai/                           the AI kit for coding assistants
examples/pools/               the City and Pool sample screens and server
tests/                        105 pytest tests
```

MIT, like Attritect.
