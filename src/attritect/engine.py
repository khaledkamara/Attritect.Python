"""The engine, a per-request session and the one generic service that runs every page (C#: AddCrudEngine,
CrudService<TModel, TEntity>, CrudQueryBuilder, PageMapper).

    engine = (CrudEngine(SqliteStore("app.db"), CrudEngineOptions(multi_tenancy=True))
              .add_pages(CityModel, PoolModel)
              .add_events(PoolModel, PoolEvents())
              .verify())
    pools = engine.session(user).page(PoolModel)
    pools.create({"name": "Smouha", "cityId": 1})
"""

from __future__ import annotations

import re
from dataclasses import is_dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from . import schema as S
from . import validation
from . import values as V
from .attributes import EmptyWhen, RequiredWhen
from .errors import CrudConflictError, CrudForbiddenError, CrudNotFoundError, CrudValidationError
from .events import (
    BeforePageEvent, Created, Creating, CrudPageEvents, Deleted, Deleting, Listed, Listing, Operation, PageEvent,
    Purged, Purging, Restored, Restoring, Updated, Updating, Validating, Viewed, Viewing,
)
from .metadata import PageMetadata, PageRegistry, PropertyMetadata
from .options import CrudEngineOptions
from .predicate import Predicate
from .query import PagedResult, PageQuery, Sort
from .security import (
    ClaimsPermissionProvider, CrudAccess, CrudUser, FieldAccess, PermissionProvider, RowRule, TenantContext,
)
from .store import CrudStore

_INT = re.compile(r"^-?\d+$")


class CrudEngine:
    """Register pages, events, row rules and behaviors once at startup, then open a session per request."""

    def __init__(self, store: CrudStore, options: CrudEngineOptions | None = None,
                 permissions: Callable[[CrudUser], PermissionProvider] | None = None,
                 clock: Callable[[], datetime] | None = None) -> None:
        """``permissions`` builds the permission provider for a caller; default ClaimsPermissionProvider (deny by
        default). ``clock`` is for audit fields; tests can fix it."""
        self.store = store
        self.options = options or CrudEngineOptions()
        self.registry = PageRegistry(self.options)
        purge = self.options.purge_needs_explicit_permission
        self._permissions = permissions or (lambda user: ClaimsPermissionProvider(user, purge_needs_explicit_permission=purge))
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._events: dict[type, list[CrudPageEvents]] = {}
        self._behaviors: list[tuple[int, Any]] = []
        self._row_rules: dict[type, list[RowRule]] = {}
        self._verified = False

    def add_pages(self, *models: type) -> CrudEngine:
        """Registers page models (C#: AddPagesFrom). Each is checked as it is added."""
        for model in models:
            page = self.registry.add(model)
            self.store.define(page.table, page.key.name, page.columns)
        self._verified = False
        return self

    def verify(self) -> CrudEngine:
        """Runs the cross-page checks. Called on first use; call it at startup to fail fast."""
        self.registry.verify()
        self._verified = True
        return self

    def add_events(self, model: type, handler: CrudPageEvents) -> CrudEngine:
        """Page events for a model (C#: a CrudPageEvents<TModel> class registered in DI)."""
        handlers = self._events.setdefault(model, [])
        handlers.append(handler)
        handlers.sort(key=lambda h: h.order)
        return self

    def add_row_rule(self, entity: type, rule: RowRule) -> CrudEngine:
        """A custom row rule for an entity, applied on every page over it (C#: ICrudRowRule<TEntity>). Return the rows
        the caller may see and change as a Predicate, or None for all."""
        self._row_rules.setdefault(entity, []).append(rule)
        return self

    def use(self, behavior: Any, order: int = 0) -> CrudEngine:
        """Code around every operation (C#: ICrudBehavior<TModel>): a CrudBehavior or a function
        ``(operation, next) -> result``. Lower order runs outermost."""
        self._behaviors.append((order, behavior))
        self._behaviors.sort(key=lambda item: item[0])
        return self

    def session(self, user: CrudUser, tenant: TenantContext | None = None,
                permissions: PermissionProvider | None = None) -> CrudSession:
        """A per-request view of the engine for one caller. ``tenant`` defaults to the user's single tenant
        membership, or none."""
        if not self._verified:
            self.verify()
        tenant = tenant or TenantContext.resolve(user, None)
        permissions = permissions or self._permissions(user)
        return CrudSession(self, user, tenant, permissions, CrudAccess(permissions, user, tenant, self._row_rules))

    def handlers(self, model: type) -> list[CrudPageEvents]:
        return self._events.get(model, [])

    def behaviors(self) -> list[Any]:
        return [behavior for _, behavior in self._behaviors]

    def now(self) -> datetime:
        return self._clock()

    def dump(self, value: Any) -> Any:
        """A value as JSON-ready data: page models as dicts of their JSON names, dates as ISO 8601 UTC text, enums as
        their value."""
        if isinstance(value, PagedResult):
            return {"items": [self.dump(item) for item in value.items], "total": value.total, "page": value.page,
                    "size": value.size}
        if isinstance(value, Enum):
            return value.value
        if isinstance(value, datetime):
            return V.format_date(value)
        if isinstance(value, dict):
            return {str(k): self.dump(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self.dump(v) for v in value]
        page = self.registry.get_by_model(type(value))
        if page is not None:
            return {p.json_name: self.dump(getattr(value, p.name, None)) for p in page.properties}
        if is_dataclass(value) and not isinstance(value, type):
            return {k: self.dump(v) for k, v in vars(value).items()}
        return value


class CrudSession:
    """One caller's view of the engine, for one request (C#: a DI scope)."""

    def __init__(self, engine: CrudEngine, user: CrudUser, tenant: TenantContext, permissions: PermissionProvider,
                 access: CrudAccess) -> None:
        self.engine = engine
        self.user = user
        self.tenant = tenant
        self.permissions = permissions
        self.access = access
        self._services: dict[str, CrudService] = {}

    def page(self, page: Any) -> CrudService:
        """The service of a page, by model class or page id."""
        meta = self.engine.registry.resolve(page)
        if meta is None:
            raise CrudNotFoundError(f"Page '{page.__name__ if isinstance(page, type) else page}' was not found.")
        if meta.id not in self._services:
            self._services[meta.id] = CrudService(self, meta)
        return self._services[meta.id]


def _one_of(value: Any, expected: tuple[Any, ...]) -> bool:
    return any(V.same(V.scalar(value), V.scalar(v)) for v in expected)


def _parse_input(p: PropertyMetadata, raw: Any) -> tuple[Any, str | None]:
    """The value of one JSON member, or an error message."""
    label = p.label
    if raw is None:
        return (None, None) if p.nullable else (None, f"{label} is required.")
    kind = p.kind
    if kind == "string":
        return (raw, None) if isinstance(raw, str) else (None, f"{label} must be text.")
    if kind == "int":
        if isinstance(raw, int) and not isinstance(raw, bool):
            return raw, None
        if isinstance(raw, float) and raw.is_integer():
            return int(raw), None
        if isinstance(raw, str) and _INT.match(raw.strip()):
            return int(raw.strip()), None
        return None, f"{label} must be a whole number."
    if kind == "float":
        if V.is_number(raw):
            return float(raw), None
        if isinstance(raw, str):
            parsed = V.from_text(raw, "float")
            if parsed is not None:
                return parsed, None
        return None, f"{label} must be a number."
    if kind == "bool":
        return (raw, None) if isinstance(raw, bool) else (None, f"{label} must be true or false.")
    if kind == "date":
        date = V.utc(raw) if isinstance(raw, datetime) else V.parse_date(raw) if isinstance(raw, str) else None
        return (None, f"{label} must be a date.") if date is None else (date, None)
    if kind == "enum":
        member = V.enum_from(p.enum, raw) if isinstance(raw, (str, int, Enum)) else None
        if member is None:
            choices = ", ".join(str(v) for v in V.enum_values(p.enum))  # type: ignore[arg-type]
            return None, f"{label} must be one of {choices}."
        return member, None
    return raw, None


class CrudService:
    """Runs one page for one caller. Permissions, tenant isolation, row rules, restricted fields, validation, events
    and soft delete are enforced here, once, for all pages. Reads and writes return page model objects."""

    def __init__(self, session: CrudSession, page: PageMetadata) -> None:
        self.session = session
        self.page = page
        self._field_access: FieldAccess | None = None

    # ------------------------------------------------------------ public operations (behaviors -> permission -> core)

    def list(self, query: PageQuery | dict[str, Any] | None = None) -> PagedResult:
        q = PageQuery.of(query)
        return self._run(["view"], "list", (q,), lambda: self._list_rows(q, "active"))

    def get(self, id: Any) -> Any:
        return self._run(["view"], "get", (id,), lambda: self._get(id))

    def create(self, input: dict[str, Any] | Any) -> Any:
        """``input`` is request JSON as a dict (JSON or attribute names), or a page model object."""
        return self._run(["create"], "create", (input,), lambda: self._create(self._as_dict(input)))

    def update(self, id: Any, input: dict[str, Any] | Any) -> Any:
        """A full replace of the editable fields."""
        return self._run(["update"], "update", (id, input), lambda: self._update(id, self._as_dict(input)))

    def delete(self, id: Any) -> None:
        self._run(["delete"], "delete", (id,), lambda: self._delete(id))

    def list_deleted(self, query: PageQuery | dict[str, Any] | None = None) -> PagedResult:
        q = PageQuery.of(query)

        def core() -> PagedResult:
            self._ensure_soft_delete()
            return self._list_rows(q, "deleted")

        return self._run(["restore", "purge"], "list_deleted", (q,), core)

    def restore(self, id: Any) -> Any:
        return self._run(["restore"], "restore", (id,), lambda: self._restore(id))

    def purge(self, id: Any) -> None:
        self._run(["purge"], "purge", (id,), lambda: self._purge(id))

    def lookup(self, search: str | None = None, ids: list[Any] | None = None, take: int = 20) -> list[dict[str, Any]]:
        """Options for drop-downs on other pages: [{value, text}] rows the caller can see (C#: LookupAsync)."""
        self._ensure_permitted(["view"])
        text = self.page.lookup_text
        key = self.page.key.name
        where = self._read_scope("active")
        if ids:
            where = Predicate.and_(where, Predicate.in_(key, [self._parse_key(i) for i in ids]))
        elif search:
            where = Predicate.and_(where, Predicate.compare(text.name, "contains", search, True,
                                                            self._options.text_normalization == "arabic"))
        take = min(max(take, 1), self._options.max_page_size)
        rows = self._store.find(self.page.table, where, [Sort(text.name)], 0, take)
        hidden = text.name in self._fields().hidden
        return [{"value": r[key], "text": str(r[key] if hidden else V.scalar(r.get(text.name)) or "")} for r in rows]

    def is_visible(self, id: Any) -> bool:
        """Whether the caller can see a row (tenant, row rules, fixed filters). Used to check lookups."""
        key = self._try_parse_key(id)
        if key is None:
            return False
        where = Predicate.and_(self._read_scope("active"), Predicate.eq(self.page.key.name, key))
        return self._store.count(self.page.table, where) > 0

    def is_unique(self, field: str, value: str | None, exclude_id: Any = None,
                  others: dict[str, str | None] | None = None) -> bool:
        """Remote check for a unique field (C#: IsUniqueAsync), e.g. while the user types. ``others`` holds values of
        the property named by Unique(within=...)."""
        p = self.page.find(field)
        if p is not None and p.name in self._fields().hidden:
            raise CrudValidationError("field", f"You can't check '{p.json_name}'.")
        if p is None or p.unique is None:
            raise CrudValidationError("field", f"'{field}' isn't a unique field.")
        values: dict[str, Any] = {p.name: None if not value else self._parse_filter_value(p, value, "value")}
        within = self.page.find(p.unique.within) if p.unique.within else None
        if within is not None:
            raw = next((v for k, v in (others or {}).items() if V.norm(k) == V.norm(within.name)), None)
            values[within.name] = None if not raw else self._parse_filter_value(within, raw, within.json_name)
        key = None if exclude_id is None else self._parse_key(exclude_id)
        return not self._exists_with_value(p, values, key)

    def validate(self, input: dict[str, Any] | Any, id: Any = None) -> None:
        """Runs the save-time validation without saving (C#: ValidateAsync). Raises CrudValidationError."""
        self._ensure_can_write()
        model, input_errors = self._read_input(self._as_dict(input))
        key = None if id is None else self._parse_key(id)
        if key is None:
            self._clear_read_only(model)
            self._set_on_create(model)
        else:
            entity = self._find_for_update(key, "active")
            if entity is not None:
                self._keep_read_only(model, entity)
        self._validate(model, key, input_errors)

    def schema(self) -> dict[str, Any]:
        """The JSON page schema any UI can render (C#: GET /api/crud/{page}/schema)."""
        self._ensure_permitted(["view"])
        permissions = self.session.permissions

        def allowed(action: str) -> bool:
            return not (self.page.api_read_only and action != "view") and \
                permissions.is_allowed(self.page.permission, action)

        lookups: dict[str, dict[str, Any]] = {}
        for p in self.page.properties:
            if p.lookup is None or p.field is None:
                continue
            target = self.session.page(p.lookup.page)
            entry: dict[str, Any] = {"page": target.page.id}
            if p.lookup.preload and permissions.is_allowed(target.page.permission, "view"):
                entry["options"] = target.lookup(None, None, self._options.max_page_size)
            lookups[p.name] = entry
        soft = self.page.is_soft_delete
        return S.build(self.page, self._fields(), {
            "view": allowed("view"), "create": allowed("create"), "update": allowed("update"),
            "delete": allowed("delete"), "restore": soft and allowed("restore"), "purge": soft and allowed("purge"),
        }, lookups, self._options.case_insensitive_text, self.session.engine.dump)

    # ------------------------------------------------------------ pipeline

    @property
    def _options(self) -> CrudEngineOptions:
        return self.session.engine.options

    @property
    def _store(self) -> CrudStore:
        return self.session.engine.store

    def _run(self, actions: list[str], name: str, args: tuple[Any, ...], core: Callable[[], Any]) -> Any:
        def inner() -> Any:
            self._ensure_permitted(actions)
            return core()

        operation = Operation(self.page.id, actions[0], name, args)
        call = inner
        for behavior in reversed(self.session.engine.behaviors()):
            call = _wrap(behavior, operation, call)
        return call()

    def _ensure_permitted(self, actions: list[str]) -> None:
        """Deny by default: the caller needs one of the actions on this page (C#: EnsurePermittedAsync)."""
        if not self._options.enforce_permissions_in_service:
            return
        if any(self.session.permissions.is_allowed(self.page.permission, action) for action in actions):
            return
        raise CrudForbiddenError(f"You don't have permission for this action on '{self.page.id}'.")

    def _publish(self, method: str, e: PageEvent) -> None:
        for handler in self.session.engine.handlers(self.page.model):
            getattr(handler, method)(e)

    def _throw_if_stopped(self, e: BeforePageEvent, cancel_means_forbidden: bool = False) -> None:
        if e.errors:
            raise CrudValidationError(self._error_keys(e.errors))
        if e.canceled:
            reason = e.cancel_message or "The operation was canceled."
            raise CrudForbiddenError(reason) if cancel_means_forbidden else CrudConflictError(reason)

    def _error_keys(self, errors: dict[str, list[str]]) -> dict[str, list[str]]:
        """Event errors keyed by JSON name, whichever name the handler used."""
        result: dict[str, list[str]] = {}
        for field, messages in errors.items():
            p = self.page.find(field)
            result.setdefault(p.json_name if p else field, []).extend(messages)
        return result

    # ------------------------------------------------------------ scopes

    def _row_state(self, state: str) -> Predicate:
        if not self.page.is_soft_delete or state == "any":
            return Predicate.true()
        return Predicate.eq(self.page.soft_delete_flag or "", state == "deleted")

    def _no_active_tenant(self) -> CrudForbiddenError:
        return CrudForbiddenError(f"'{self.page.id}' needs an active tenant. Select a tenant and try again.")

    def _tenant_scope(self, for_write: bool) -> Predicate:
        """C#: CrudQueryBuilder.ApplyTenantScope."""
        tenant_id = self.session.tenant.tenant_id
        is_host = self.session.tenant.is_host
        column = self.page.tenant_property or ""
        if self.page.tenancy == "tenant":
            if tenant_id is None:
                if is_host:
                    return Predicate.true()
                raise self._no_active_tenant()
            return Predicate.eq(column, tenant_id)
        if self.page.tenancy == "sharedWithTenantRows":
            if tenant_id is None:
                if not is_host:
                    raise self._no_active_tenant()
                return Predicate.eq(column, None) if for_write else Predicate.true()
            if for_write:
                return Predicate.eq(column, tenant_id)
            return Predicate.or_(Predicate.eq(column, tenant_id), Predicate.eq(column, None))
        return Predicate.true()

    def _fixed_filters(self) -> Predicate:
        return Predicate.and_(*(Predicate.or_(*(Predicate.eq(p.name, v) for v in p.filters))
                                for p in self.page.properties if p.filters))

    def _read_scope(self, state: str) -> Predicate:
        return Predicate.and_(self._row_state(state), self._fixed_filters(), self._tenant_scope(False),
                              self.session.access.row_filter(self.page))

    def _find_for_update(self, key: Any, state: str) -> dict[str, Any] | None:
        where = Predicate.and_(self._row_state(state), self._tenant_scope(True),
                               self.session.access.row_filter(self.page), Predicate.eq(self.page.key.name, key))
        rows = self._store.find(self.page.table, where, [], 0, 1)
        return rows[0] if rows else None

    def _find_for_read(self, key: Any) -> dict[str, Any] | None:
        where = Predicate.and_(self._read_scope("active"), Predicate.eq(self.page.key.name, key))
        rows = self._store.find(self.page.table, where, [], 0, 1)
        return rows[0] if rows else None

    def _ensure_in_row_scope(self, entity: dict[str, Any]) -> None:
        """New and changed rows must stay inside the caller's row scope (C#: EnsureInRowScope)."""
        rule = self.session.access.row_filter(self.page)
        if rule is not None and not rule.matches(entity):
            raise CrudForbiddenError(f"This {self.page.item_title} would be outside the rows you may change.")

    def _ensure_can_write(self) -> None:
        if self.page.tenancy == "shared" and not self.session.tenant.is_host:
            raise CrudForbiddenError(f"'{self.page.id}' is shared data; only the host can change it.")

    def _ensure_soft_delete(self) -> None:
        if not self.page.is_soft_delete:
            raise CrudValidationError("page", f"'{self.page.id}' deletes rows permanently; it has no deleted rows.")

    def _not_found(self, id: Any) -> CrudNotFoundError:
        return CrudNotFoundError(f"'{self.page.id}' with id '{id}' was not found.")

    # ------------------------------------------------------------ parsing and mapping

    def _fields(self) -> FieldAccess:
        if self._field_access is None:
            self._field_access = self.session.access.field_access(self.page)
        return self._field_access

    def _as_dict(self, input: Any) -> dict[str, Any]:
        if isinstance(input, dict):
            return input
        if isinstance(input, self.page.model):
            return {p.name: getattr(input, p.name) for p in self.page.properties}
        return dict(vars(input))

    def _try_parse_key(self, id: Any) -> Any:
        if id is None or isinstance(id, bool):
            return None
        if self.page.key.kind == "int":
            if isinstance(id, int):
                return id
            if isinstance(id, float) and id.is_integer():
                return int(id)
            return int(id.strip()) if isinstance(id, str) and _INT.match(id.strip()) else None
        return str(id) if isinstance(id, (str, int, float)) else None

    def _parse_key(self, id: Any) -> Any:
        key = self._try_parse_key(id)
        if key is None:
            raise CrudValidationError("id", f"'{id}' isn't a valid key.")
        return key

    def _parse_filter_value(self, p: PropertyMetadata, text: str, field: str) -> Any:
        value = V.from_text(text, p.kind, p.enum)
        if value is None:
            expected = ("one of " + ", ".join(str(v) for v in V.enum_values(p.enum))  # type: ignore[arg-type]
                        if p.kind == "enum" else f"a valid {p.kind}")
            raise CrudValidationError(field, f"'{text}' isn't {expected} for '{p.json_name}'.")
        return value

    def _new_model(self) -> Any:
        return self.page.model()

    def _read_input(self, input: dict[str, Any]) -> tuple[Any, dict[str, list[str]]]:
        """Builds a model from request JSON: known properties only, names matched ignoring case. Values of the wrong
        type are left at their default and come back as errors, for _validate to report with the rest."""
        model = self._new_model()
        errors: dict[str, list[str]] = {}
        for raw_name, raw in input.items():
            p = self.page.find(str(raw_name))
            if p is None:
                continue  # unknown JSON members are ignored, as in ASP.NET Core
            value, error = _parse_input(p, raw)
            if error is not None:
                errors.setdefault(p.json_name, []).append(error)
            else:
                setattr(model, p.name, value)
        return model, errors

    @staticmethod
    def _set(model: Any, p: PropertyMetadata, value: Any) -> None:
        if value is None and not p.nullable:
            value = p.default
        elif p.kind == "float" and V.is_number(value):
            value = float(value)
        setattr(model, p.name, value)

    def _to_model(self, row: dict[str, Any]) -> Any:
        model = self._new_model()
        for p in self.page.properties:
            self._set(model, p, row.get(p.name))
        return model

    def _redact(self, model: Any) -> Any:
        """Hidden restricted values read as None, or the default where None isn't allowed (C#: Redact)."""
        for name in self._fields().hidden:
            p = self.page.find(name)
            setattr(model, name, p.default if p is not None and not p.nullable else None)
        return model

    def _apply(self, model: Any, entity: dict[str, Any]) -> None:
        """Only fields and server-set values are written: no over-posting (C#: PageMapper)."""
        for p in self.page.properties:
            if (p.field is not None or p.is_server_set) and not p.is_key:
                entity[p.name] = getattr(model, p.name)

    def _new_entity(self) -> dict[str, Any]:
        return {name: column.default for name, column in self.page.columns.items()}

    def _clear_read_only(self, model: Any) -> None:
        read_only = self._fields().read_only
        for p in self.page.properties:
            if p.name in read_only or p.is_server_set:
                setattr(model, p.name, p.default)

    def _keep_read_only(self, model: Any, entity: dict[str, Any]) -> None:
        read_only = self._fields().read_only
        for p in self.page.properties:
            if p.name in read_only or p.is_server_set:
                self._set(model, p, entity.get(p.name))

    def _current_user(self, column: str | None) -> Any:
        user_id = self.session.user.id
        if user_id is None or column is None:
            return None
        c = self.page.columns[column]
        return V.from_text(user_id, c.kind, c.enum)

    def _stamp(self, entity: dict[str, Any], is_new: bool) -> None:
        audit = self.page.audit
        now = self.session.engine.now()
        if is_new:
            if "created_at" in audit:
                entity[audit["created_at"]] = now
            if "created_by" in audit:
                entity[audit["created_by"]] = self._current_user(audit["created_by"])
            if self.page.soft_delete_flag is not None:
                entity[self.page.soft_delete_flag] = False
            if self.page.tenant_property is not None:
                tenant_id = self.session.tenant.tenant_id
                if tenant_id is None and self.page.tenancy == "tenant":
                    raise CrudForbiddenError(f"Creating {self.page.item_title} needs an active tenant.")
                if tenant_id is None and not self.session.tenant.is_host:
                    raise self._no_active_tenant()
                entity[self.page.tenant_property] = tenant_id  # None = a shared row (host, sharedWithTenantRows)
        else:
            if "modified_at" in audit:
                entity[audit["modified_at"]] = now
            if "modified_by" in audit:
                entity[audit["modified_by"]] = self._current_user(audit["modified_by"])

    # ------------------------------------------------------------ validation

    def _exists_with_value(self, p: PropertyMetadata, values: dict[str, Any], exclude_key: Any) -> bool:
        value = values.get(p.name)
        if value is None or value == "":
            return False
        unique = p.unique
        within = self.page.find(unique.within) if unique and unique.within else None
        when = p.unique_when
        if when is not None and when[0] in values and not _one_of(values[when[0]], when[1]):
            return False  # the rule doesn't apply to this row (e.g. a Rejected enrollment)
        where = Predicate.and_(
            self._row_state("active"),
            Predicate.compare(p.name, "eq", value, p.kind == "string" and self._options.case_insensitive_text),
            Predicate.eq(within.name, values.get(within.name)) if within is not None else None,
            Predicate.in_(when[0], list(when[1])) if when is not None else None,
            None if unique is not None and not unique.per_tenant else self._tenant_scope(False),
            None if exclude_key is None else Predicate.compare(self.page.key.name, "ne", exclude_key),
        )
        return self._store.count(self.page.table, where) > 0

    def _validate(self, model: Any, existing_key: Any, input_errors: dict[str, list[str]] | None = None) -> None:
        """Values of the wrong type, rules, unique values, lookups and the Validating event; all errors in one 400
        (C#: ValidateCoreAsync). A field with a wrong-type value gets only that error, and a rule that reads it is
        skipped; the Validating event runs only once every value has its type."""
        errors: dict[str, list[str]] = {k: list(v) for k, v in (input_errors or {}).items()}
        bad = {p.name for p in self.page.properties if p.json_name in errors}
        values = {p.name: getattr(model, p.name) for p in self.page.properties}
        fields = [p for p in self.page.properties if p.field is not None]
        for p in fields:
            if p.name in bad:
                continue
            for message in validation.validate(p, values[p.name]):
                errors.setdefault(p.json_name, []).append(message)
            for message in self._conditions(p, values, bad):
                errors.setdefault(p.json_name, []).append(message)
        for p in fields:
            if p.json_name in errors:
                continue
            value = values[p.name]
            if p.unique is not None and not self._reads_bad(p, bad) and \
                    self._exists_with_value(p, values, existing_key):
                errors.setdefault(p.json_name, []).append(
                    p.unique.message or f"{p.label} '{V.scalar(value)}' is already used.")
            if p.lookup is not None and value is not None and not self.session.page(p.lookup.page).is_visible(value):
                errors.setdefault(p.json_name, []).append(f"{p.label}: '{V.scalar(value)}' isn't a valid choice.")
        if bad:
            raise CrudValidationError(errors)
        e = Validating(self.page.id, existing_key, model)
        self._publish("on_validating", e)
        for field, messages in self._error_keys(e.errors).items():
            errors.setdefault(field, []).extend(messages)
        if errors:
            raise CrudValidationError(errors)

    def _reads_bad(self, p: PropertyMetadata, bad: set[str]) -> bool:
        """Whether p's Unique rule reads a field whose value had the wrong type."""
        within = self.page.find(p.unique.within) if p.unique and p.unique.within else None
        return (within is not None and within.name in bad) or (p.unique_when is not None and p.unique_when[0] in bad)

    def _conditions(self, p: PropertyMetadata, values: dict[str, Any], bad: set[str] = frozenset()) -> list[str]:
        """RequiredWhen / EmptyWhen messages; a rule on a field with a wrong-type value is skipped."""
        errors = []
        value = values.get(p.name)
        empty = value is None or (isinstance(value, str) and value.strip() == "")
        for rule, other_name, expected in p.conditions:
            if other_name in bad or not _one_of(values.get(other_name), expected):
                continue
            other = self.page.find(other_name)
            shown = " or ".join(str(V.scalar(v)) for v in expected)
            other_label = other.label if other is not None else other_name
            if isinstance(rule, RequiredWhen) and empty:
                errors.append(rule.message or f"{p.label} is required when {other_label} is {shown}.")
            elif isinstance(rule, EmptyWhen) and not empty:
                errors.append(rule.message or f"{p.label} must be empty when {other_label} is {shown}.")
        return errors

    def _set_on_create(self, model: Any) -> None:
        for p in self.page.properties:
            if p.set_on_create:
                setattr(model, p.name, p.set_on_create[0])

    # ------------------------------------------------------------ core steps

    def _list_rows(self, query: PageQuery, state: str) -> PagedResult:
        self.session.access.ensure_not_probing(self.page, list(query.filters), [s.field for s in query.sort])
        listing = Listing(self.page.id, query)
        self._publish("on_listing", listing)
        self._throw_if_stopped(listing, True)
        query = listing.query
        search = self._build_search(query.filters, listing.accepted_filters)
        page, size = self._paging(query.page, query.size)
        where = Predicate.and_(self._read_scope(state), search, *listing.filters)
        total = self._store.count(self.page.table, where)
        rows = self._store.find(self.page.table, where, self._build_sort(query.sort), (page - 1) * size, size)
        result = PagedResult([self._redact(self._to_model(row)) for row in rows], total, page, size)
        self._publish("on_listed", Listed(self.page.id, query, result))
        return result

    def _paging(self, page: int | None, size: int | None) -> tuple[int, int]:
        page = 1 if page is None else page
        size = self._options.default_page_size if size is None else size
        if page < 1:
            raise CrudValidationError("page", "Page must be 1 or greater.")
        if size < 1:
            raise CrudValidationError("size", "Size must be 1 or greater.")
        return page, min(size, self._options.max_page_size)

    def _build_sort(self, sort: list[Sort]) -> list[Sort]:
        if not sort:
            order = list(self.page.default_sort)
        else:
            order = []
            for s in sort:
                p = self.page.find(s.field)
                if p is None or not ((p.grid is not None and p.grid.sortable) or p.is_key):
                    raise CrudValidationError("sort", f"You can't sort on '{s.field}'.")
                order.append(Sort(p.name, s.descending))
        if all(o.field != self.page.key.name for o in order):
            order.append(Sort(self.page.key.name))  # stable paging
        return order

    def _build_search(self, filters: dict[str, str], accepted: set[str]) -> Predicate:
        """f.* filters to a predicate (C#: CrudQueryBuilder.ApplyFilters)."""
        parts: list[Predicate] = []
        ranges: dict[str, dict[str, str]] = {}
        compare_ops = {"eq": "eq", "notEq": "ne", "gt": "gt", "gte": "gte", "lt": "lt", "lte": "lte"}
        for key, text in filters.items():
            if key.lower() in accepted:
                continue
            name, _, suffix = key.partition(".")
            p = self.page.find(name)
            op = (p.search.op if p.search else "eq" if p.lookup else None) if p else None
            is_range = suffix in ("from", "to")
            if p is None or op is None or (suffix and not (op == "between" and is_range)) or \
                    (op == "between" and not is_range):
                raise CrudValidationError(key, f"'{key}' isn't a searchable field.")
            if text == "":
                continue
            if op == "between":
                ranges.setdefault(p.name, {})[suffix] = text
                continue
            ignore_case, arabic = self._text_options(p)
            if op == "in":
                items = [v.strip() for v in re.split("[,،]", text) if v.strip()]
                parts.append(Predicate.compare(p.name, "in", [self._parse_filter_value(p, v, key) for v in items],
                                               ignore_case, arabic))
            elif op == "isNull":
                flag = V.from_text(text, "bool")
                if flag is None:
                    raise CrudValidationError(key, f"'{text}' isn't true or false.")
                parts.append(Predicate.compare(p.name, "isNull", flag))
            elif op in ("contains", "startsWith"):
                parts.append(Predicate.compare(p.name, op, text, ignore_case, arabic))
            else:
                parts.append(Predicate.compare(p.name, compare_ops[op], self._parse_filter_value(p, text, key),
                                               ignore_case, arabic))
        for name, bounds in ranges.items():
            p = self.page.find(name)
            assert p is not None
            if "from" in bounds:
                parts.append(Predicate.compare(name, "gte",
                                               self._parse_filter_value(p, bounds["from"], f"{p.json_name}.from")))
            if "to" in bounds:
                parts.append(Predicate.compare(name, "lte",
                                               self._parse_filter_value(p, bounds["to"], f"{p.json_name}.to")))
        return Predicate.and_(*parts)

    def _text_options(self, p: PropertyMetadata) -> tuple[bool, bool]:
        if p.kind != "string":
            return False, False
        case = p.search.case if p.search else "default"
        normalization = p.search.normalization if p.search else "default"
        return (
            case == "insensitive" or (case == "default" and self._options.case_insensitive_text),
            normalization == "arabic" or (normalization == "default" and self._options.text_normalization == "arabic"),
        )

    def _get(self, id: Any) -> Any:
        key = self._parse_key(id)
        viewing = Viewing(self.page.id, key)
        self._publish("on_viewing", viewing)
        self._throw_if_stopped(viewing, True)
        row = self._find_for_read(key)
        if row is None:
            raise self._not_found(id)
        model = self._to_model(row)
        self._publish("on_viewed", Viewed(self.page.id, key, model))
        return self._redact(model)

    def _create(self, input: dict[str, Any]) -> Any:
        self._ensure_can_write()
        model, input_errors = self._read_input(input)
        self._clear_read_only(model)
        self._set_on_create(model)
        self._validate(model, None, input_errors)
        creating = Creating(self.page.id, None, model)
        self._publish("on_creating", creating)
        self._throw_if_stopped(creating)
        entity = self._new_entity()
        self._apply(model, entity)
        self._stamp(entity, True)
        self._ensure_in_row_scope(entity)
        saved = self._store.insert(self.page.table, self.page.key.name, entity)
        result = self._to_model(saved)
        self._publish("on_created", Created(self.page.id, saved[self.page.key.name], result))
        return self._redact(result)

    def _update(self, id: Any, input: dict[str, Any]) -> Any:
        self._ensure_can_write()
        key = self._parse_key(id)
        entity = self._find_for_update(key, "active")
        if entity is None:
            raise self._not_found(id)
        model, input_errors = self._read_input(input)
        self._keep_read_only(model, entity)
        self._validate(model, key, input_errors)
        updating = Updating(self.page.id, key, model, self._to_model(entity))
        self._publish("on_updating", updating)
        self._throw_if_stopped(updating)
        self._apply(model, entity)
        self._stamp(entity, False)
        self._ensure_in_row_scope(entity)
        self._store.update(self.page.table, self.page.key.name, key, entity)
        result = self._to_model(entity)
        self._publish("on_updated", Updated(self.page.id, key, result))
        return self._redact(result)

    def _delete(self, id: Any) -> None:
        self._ensure_can_write()
        key = self._parse_key(id)
        entity = self._find_for_update(key, "active")
        if entity is None:
            raise self._not_found(id)
        model = self._to_model(entity)
        deleting = Deleting(self.page.id, key, model)
        self._publish("on_deleting", deleting)
        self._throw_if_stopped(deleting)
        self._ensure_not_referenced(key)
        if self.page.is_soft_delete:
            entity[self.page.soft_delete_flag or ""] = True
            if "deleted_at" in self.page.audit:
                entity[self.page.audit["deleted_at"]] = self.session.engine.now()
            if "deleted_by" in self.page.audit:
                entity[self.page.audit["deleted_by"]] = self._current_user(self.page.audit["deleted_by"])
            self._store.update(self.page.table, self.page.key.name, key, entity)
        else:
            self._store.remove(self.page.table, self.page.key.name, key)
        self._publish("on_deleted", Deleted(self.page.id, key, model))

    def _ensure_not_referenced(self, key: Any) -> None:
        """A row that other pages still point to (through Lookup) can't be deleted (C#: EnsureNotReferencedAsync)."""
        registry = self.session.engine.registry
        for other in registry.all():
            for p in other.properties:
                if p.lookup is None or registry.resolve(p.lookup.page) is not self.page:
                    continue
                active = Predicate.eq(other.soft_delete_flag or "", False) if other.is_soft_delete else None
                if self._store.count(other.table, Predicate.and_(active, Predicate.eq(p.name, key))) > 0:
                    raise CrudConflictError(f"{self.page.item_title} is still used in {other.title}; remove it there "
                                            "first.")

    def _restore(self, id: Any) -> Any:
        self._ensure_soft_delete()
        self._ensure_can_write()
        key = self._parse_key(id)
        entity = self._find_for_update(key, "deleted")
        if entity is None:
            raise self._not_found(id)
        model = self._to_model(entity)
        restoring = Restoring(self.page.id, key, model)
        self._publish("on_restoring", restoring)
        self._throw_if_stopped(restoring)
        values = {p.name: getattr(model, p.name) for p in self.page.properties}
        for p in self.page.properties:
            if p.unique is not None and self._exists_with_value(p, values, key):
                raise CrudConflictError(f"{p.label} '{V.scalar(values[p.name])}' is now used by another "
                                        f"{self.page.item_title}; change or delete that one before restoring.")
        entity[self.page.soft_delete_flag or ""] = False
        for slot in ("deleted_at", "deleted_by"):
            if slot in self.page.audit:
                entity[self.page.audit[slot]] = None
        self._store.update(self.page.table, self.page.key.name, key, entity)
        result = self._to_model(entity)
        self._publish("on_restored", Restored(self.page.id, key, result))
        return self._redact(result)

    def _purge(self, id: Any) -> None:
        self._ensure_soft_delete()
        self._ensure_can_write()
        key = self._parse_key(id)
        entity = self._find_for_update(key, "deleted")
        if entity is None:
            raise self._not_found(id)
        model = self._to_model(entity)
        purging = Purging(self.page.id, key, model)
        self._publish("on_purging", purging)
        self._throw_if_stopped(purging)
        self._store.remove(self.page.table, self.page.key.name, key)
        self._publish("on_purged", Purged(self.page.id, key, model))


def _wrap(behavior: Any, operation: Operation, next: Callable[[], Any]) -> Callable[[], Any]:
    around = getattr(behavior, "around", None)
    if around is not None:
        return lambda: around(operation, next)
    return lambda: behavior(operation, next)
