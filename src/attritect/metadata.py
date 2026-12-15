"""Page metadata and the startup checks (C#: PageMetadata, PageRegistry, PageMetadataProvider and the CRUD0xx
analyzers). The C# library reports the CRUD0xx rules while you type; here they run when a page is added, and
``attritect-check`` runs them in CI."""

from __future__ import annotations

import inspect
import re
import types
import typing
from dataclasses import dataclass, field as dataclass_field
from datetime import datetime
from enum import Enum
from typing import Any, Union

from . import values as V
from .attributes import (
    SEARCH_OPS, CrudPage, EmptyWhen, Field, Filter, Grid, Key, Lookup, RequiredWhen, Restricted, RowAction, Rule,
    ScopeBy, Search, ServerSet, SetOnCreate, Unique,
)
from .errors import PageDefinitionError
from .options import CrudEngineOptions
from .query import Sort


@dataclass(frozen=True)
class Column:
    """One entity attribute, as stores see it."""

    kind: str
    enum: type[Enum] | None
    nullable: bool
    default: Any


@dataclass
class PropertyMetadata:
    """One property of a page model, after the startup checks (C#: PropertyMetadata)."""

    name: str
    json_name: str
    kind: str
    enum: type[Enum] | None
    nullable: bool
    is_key: bool
    label: str
    grid: Grid | None
    field: Field | None
    search: Search | None
    filters: list[Any]
    unique: Unique | None
    is_server_set: bool
    restriction: str | None
    lookup: Lookup | None
    rules: list[Rule]
    default: Any
    index: int
    # (rule, the other property's name, its typed values) for RequiredWhen / EmptyWhen
    conditions: list[tuple[Rule, str, tuple[Any, ...]]] = dataclass_field(default_factory=list)
    # Unique(when=...): (the other property's name, its typed values)
    unique_when: tuple[str, tuple[Any, ...]] | None = None
    # SetOnCreate: (typed value,) or () when the property has none
    set_on_create: tuple[Any, ...] = ()

    @property
    def is_text(self) -> bool:
        return self.kind == "string"


@dataclass
class PageMetadata:
    """Everything the engine knows about one page (C#: PageMetadata). Built once, when the page is added.
    ``tenancy`` is "none", "tenant", "shared" or "sharedWithTenantRows" (after "auto" is decided)."""

    id: str
    model: type
    entity: type
    table: str
    title: str
    item_title: str
    group: str | None
    permission: str
    api_read_only: bool
    tenancy: str
    tenant_property: str | None
    is_soft_delete: bool
    soft_delete_flag: str | None
    key: PropertyMetadata
    properties: list[PropertyMetadata]
    default_sort: list[Sort]
    lookup_text: PropertyMetadata
    own_rows: bool
    scope_by: list[ScopeBy]
    row_actions: list[RowAction]
    audit: dict[str, str]
    columns: dict[str, Column]

    def find(self, name: str) -> PropertyMetadata | None:
        """Finds a property by attribute or JSON name, ignoring case and underscores."""
        folded = V.norm(name)
        return next((p for p in self.properties if V.norm(p.name) == folded), None)


def _type_of(hint: Any) -> tuple[str, type[Enum] | None, bool] | None:
    """(kind, enum, nullable) of an annotation, or None when it isn't a supported type."""
    nullable = False
    origin = typing.get_origin(hint)
    if origin is Union or origin is types.UnionType:
        args = [a for a in typing.get_args(hint) if a is not type(None)]
        if len(args) != 1:
            return None
        nullable, hint = True, args[0]
    if hint is str:
        return "string", None, nullable
    if hint is bool:
        return "bool", None, nullable
    if hint is int:
        return "int", None, nullable
    if hint is float:
        return "float", None, nullable
    if isinstance(hint, type) and issubclass(hint, datetime):
        return "date", None, nullable
    if isinstance(hint, type) and issubclass(hint, Enum):
        if not all(isinstance(m.value, (str, int)) and not isinstance(m.value, bool) for m in hint):
            return None
        return "enum", hint, nullable
    return None


def _hints(cls: type) -> dict[str, Any]:
    try:
        hints = typing.get_type_hints(cls, include_extras=True)
    except Exception as error:  # an annotation that doesn't resolve
        raise PageDefinitionError("CRUD020", f"'{cls.__name__}' has an annotation that doesn't resolve: {error}.")
    return {name: hint for name, hint in hints.items()
            if not name.startswith("_") and typing.get_origin(hint) is not typing.ClassVar}


def _split(hint: Any) -> tuple[Any, tuple[Any, ...]]:
    if typing.get_origin(hint) is typing.Annotated:
        return hint.__origin__, tuple(hint.__metadata__)
    return hint, ()


def _has_default(cls: type, name: str) -> bool:
    return any(name in klass.__dict__ for klass in cls.__mro__ if klass is not object)


_MISSING_TYPE = "needs a type: str, int, float, bool, datetime or an Enum (optionally `| None`)"


def _check_constructor(cls: type, what: str) -> None:
    try:
        inspect.signature(cls).bind()
    except TypeError:
        raise PageDefinitionError("CRUD009", f"{what} '{cls.__name__}' needs a constructor that takes no arguments.")
    except ValueError:
        pass  # no signature to inspect (a builtin); creating it will tell


class PageRegistry:
    """All pages of an engine and the startup checks."""

    def __init__(self, options: CrudEngineOptions) -> None:
        self.options = options
        self._by_id: dict[str, PageMetadata] = {}
        self._by_model: dict[type, PageMetadata] = {}

    def add(self, model: type) -> PageMetadata:
        page = build(model, self.options)
        if page.id in self._by_id:
            raise PageDefinitionError("CRUD010", f"Page id '{page.id}' is used by more than one page model.")
        self._by_id[page.id] = page
        self._by_model[model] = page
        return page

    def get(self, id: str) -> PageMetadata | None:
        return self._by_id.get(id)

    def get_by_model(self, model: type) -> PageMetadata | None:
        return self._by_model.get(model)

    def resolve(self, page: Any) -> PageMetadata | None:
        """A page by model class, page id or model class name."""
        if isinstance(page, type):
            return self._by_model.get(page)
        if isinstance(page, str):
            return self._by_id.get(page) or next((p for p in self._by_id.values() if p.model.__name__ == page), None)
        return None

    def all(self) -> list[PageMetadata]:
        return list(self._by_id.values())

    def verify(self) -> None:
        """Cross-page checks, run once every page is added: lookup targets must be pages of the same key kind."""
        for page in self._by_id.values():
            for p in page.properties:
                if p.lookup is None:
                    continue
                target = self.resolve(p.lookup.page)
                if target is None:
                    raise PageDefinitionError("CRUD008", f"Property '{page.id}.{p.name}': '{_name(p.lookup.page)}' "
                                                         "isn't a registered @crud_page model.")
                if not (target.key.kind == p.kind or (target.key.kind == "int" and p.kind == "float")):
                    raise PageDefinitionError("CRUD023", f"Property '{page.id}.{p.name}' is {p.kind}, but "
                                                         f"'{target.id}' has a {target.key.kind} key.")


def _name(page: Any) -> str:
    return page.__name__ if isinstance(page, type) else str(page)


def _table_name(model: type) -> str:
    """"CourseModel" -> "Course": the table of a page with no entity class."""
    name = model.__name__
    for suffix in ("Model", "Page"):
        if name.endswith(suffix) and len(name) > len(suffix):
            return name[: -len(suffix)]
    return name


def _derived_entity(model: type, settings: CrudPage, options: CrudEngineOptions) -> type:
    """The stored class of a page with no entity: the model's attributes (markers dropped), plus the tenant column
    (multi-tenancy on, the page not shared), the soft-delete flag (delete="soft") and the audit columns."""
    hints: dict[str, Any] = {}
    defaults: dict[str, Any] = {}
    for name, hint in _hints(model).items():
        hints[name] = _split(hint)[0]
        if _has_default(model, name):
            defaults[name] = getattr(model, name)
    extra: dict[str, tuple[Any, Any]] = {}
    if options.multi_tenancy and settings.tenancy != "shared":
        extra[options.tenant_property] = (int | None, None)
    if settings.delete == "soft" or (settings.delete == "auto" and options.default_delete_mode == "soft"):
        extra[options.soft_delete_flag] = (bool, False)
    for slot, column in options.audit_fields.items():
        extra[column] = (datetime | None if slot.endswith("_at") else str | None, None)
    for name, (hint, default) in extra.items():
        if name not in hints:
            hints[name] = hint
            defaults[name] = default
    return type(_table_name(model), (), {"__annotations__": hints, "__module__": model.__module__, **defaults})


def build(model: type, options: CrudEngineOptions) -> PageMetadata:
    """Builds and checks the metadata of one page model. Cross-page checks are in PageRegistry.verify()."""
    if not isinstance(model, type):
        raise PageDefinitionError("CRUD008", f"'{model!r}' isn't a class.")
    settings: CrudPage | None = model.__dict__.get("__crud_page__")
    if settings is None:
        raise PageDefinitionError("CRUD008", f"'{model.__name__}' isn't a @crud_page model.")
    entity = settings.entity
    if entity is None:
        entity = _derived_entity(model, settings, options)
    if not isinstance(entity, type):
        raise PageDefinitionError("CRUD001", f"Page '{settings.id}': entity must be a class, or leave it out to "
                                             "store the page model's own attributes.")
    _check_constructor(model, "Page model")
    _check_constructor(entity, "Entity")
    camel = options.json_names == "camel"

    # Entity columns, from the entity's annotated attributes.
    columns: dict[str, Column] = {}
    for name, hint in _hints(entity).items():
        typed = _type_of(_split(hint)[0])
        if typed is None:
            raise PageDefinitionError("CRUD020", f"Entity attribute '{entity.__name__}.{name}' {_MISSING_TYPE}.")
        if not _has_default(entity, name):
            raise PageDefinitionError("CRUD024", f"Entity attribute '{entity.__name__}.{name}' needs a default "
                                                 "value, e.g. = None.")
        columns[name] = Column(typed[0], typed[1], typed[2], getattr(entity, name))

    # Every annotated attribute of the model is a page property (C#: every public property).
    properties: list[PropertyMetadata] = []
    for index, (name, hint) in enumerate(_hints(model).items()):
        if name not in columns:
            raise PageDefinitionError("CRUD003", f"Property '{name}': '{entity.__name__}' has no '{name}'. Page "
                                                 "properties map to entity attributes by name.")
        base, marks = _split(hint)
        typed = _type_of(base)
        if typed is None:
            raise PageDefinitionError("CRUD020", f"Property '{model.__name__}.{name}' {_MISSING_TYPE}.")
        column = columns[name]
        if typed[0] != column.kind or typed[1] is not column.enum:
            raise PageDefinitionError("CRUD020", f"Property '{model.__name__}.{name}' is {typed[0]}, but "
                                                 f"'{entity.__name__}.{name}' is {column.kind}.")
        if not _has_default(model, name):
            raise PageDefinitionError("CRUD024", f"Property '{model.__name__}.{name}' needs a default value, "
                                                 "e.g. = None.")

        def one(kind: type) -> Any:
            return next((m for m in marks if isinstance(m, kind) or m is kind), None)

        search, field, grid, restricted = one(Search), one(Field), one(Grid), one(Restricted)
        is_key, server_set = one(Key) is not None, one(ServerSet) is not None
        if isinstance(search, type):
            search = Search()
        if isinstance(field, type):
            field = Field()
        if isinstance(grid, type):
            grid = Grid()
        if search is not None and search.op not in SEARCH_OPS:
            raise PageDefinitionError("CRUD005", f"Property '{name}': '{search.op}' isn't a search operator. "
                                                 f"Use one of {', '.join(SEARCH_OPS)}.")
        if search is not None and search.op in ("contains", "startsWith") and typed[0] != "string":
            raise PageDefinitionError("CRUD004", f"Property '{name}': {search.op} works on text properties only.")
        if server_set and field is not None:
            raise PageDefinitionError("CRUD018", f"Property '{name}': a ServerSet value isn't a form field; remove "
                                                 "Field() and show it with Grid().")
        if restricted is not None:
            if not re.fullmatch(r"[A-Za-z0-9-]+", restricted.name):
                raise PageDefinitionError("CRUD016", f"Property '{name}': restriction name '{restricted.name}' may "
                                                     "use letters, digits and '-' only.")
            if is_key:
                raise PageDefinitionError("CRUD016", f"Property '{name}': the key can't be restricted.")
        rules = [m() if isinstance(m, type) else m for m in marks
                 if (isinstance(m, Rule) or (isinstance(m, type) and issubclass(m, Rule)))
                 and not isinstance(m, (RequiredWhen, EmptyWhen))]
        unique = one(Unique)
        set_on_create = one(SetOnCreate)
        if set_on_create is not None and field is None:
            server_set = True
        properties.append(PropertyMetadata(
            name=name,
            json_name=V.camel(name) if camel else name,
            kind=typed[0],
            enum=typed[1],
            nullable=typed[2],
            is_key=is_key,
            label=(field.label if field else None) or (grid.title if grid else None) or V.humanize(name),
            grid=grid,
            field=field,
            search=search,
            filters=[m.value for m in marks if isinstance(m, Filter)],
            unique=Unique() if unique is Unique else unique,
            is_server_set=server_set,
            restriction=restricted.name if restricted else None,
            lookup=one(Lookup),
            rules=rules,
            default=getattr(model, name),
            index=index,
            conditions=[m for m in marks if isinstance(m, (RequiredWhen, EmptyWhen))],  # resolved below
            set_on_create=() if set_on_create is None else (set_on_create.value,),
        ))

    by_name = {V.norm(p.name): p for p in properties}

    def find(name: str) -> PropertyMetadata | None:
        return by_name.get(V.norm(name))

    def typed(target: PropertyMetadata, value: Any, where: str, code: str) -> Any:
        """A marker's value as the target property's type (an enum member for an enum)."""
        if target.kind == "enum":
            member = V.enum_from(target.enum, value)
            if member is None:
                raise PageDefinitionError(code, f"{where}: '{V.scalar(value)}' isn't one of {target.name}'s values.")
            return member
        if isinstance(value, str) and target.kind not in ("string", "date"):
            parsed = V.from_text(value, target.kind, target.enum)
            if parsed is None:
                raise PageDefinitionError(code, f"{where}: '{value}' isn't a {target.kind}.")
            return parsed
        return value

    def other(name: str, where: str) -> PropertyMetadata:
        target = find(name)
        if target is None:
            raise PageDefinitionError("CRUD025", f"{where} names '{name}', which isn't a property of "
                                                 f"'{model.__name__}'.")
        return target

    for p in properties:
        resolved = []
        for rule in p.conditions:
            where = f"Property '{p.name}': {type(rule).__name__}"
            target = other(rule.field, where)  # type: ignore[attr-defined]
            if not rule.values:  # type: ignore[attr-defined]
                raise PageDefinitionError("CRUD025", f"{where} needs at least one value.")
            resolved.append((rule, target.name, tuple(typed(target, v, where, "CRUD025")
                                                      for v in rule.values)))  # type: ignore[attr-defined]
        p.conditions = resolved  # type: ignore[assignment]
        if p.unique is not None and p.unique.when:
            where = f"Property '{p.name}': Unique(when=...)"
            if len(p.unique.when) < 2:
                raise PageDefinitionError("CRUD025", f"{where} needs a property and at least one value.")
            target = other(str(p.unique.when[0]), where)
            p.unique_when = (target.name, tuple(typed(target, v, where, "CRUD025") for v in p.unique.when[1:]))
        if p.unique is not None and p.unique.within:
            other(p.unique.within, f"Property '{p.name}': Unique(within=...)")
        if p.set_on_create:
            p.set_on_create = (typed(p, p.set_on_create[0], f"Property '{p.name}': SetOnCreate", "CRUD026"),)

    marked = [p for p in properties if p.is_key]
    if len(marked) > 1:
        raise PageDefinitionError("CRUD002", f"Page model '{model.__name__}' has more than one Key().")
    key = marked[0] if marked else find("id")
    if key is None:
        raise PageDefinitionError("CRUD002", f"Page model '{model.__name__}' has no key; add an `id` attribute or "
                                             "mark one with Key().")
    key.is_key = True

    # Tenancy (C#: TenantScope.Auto resolves on the tenant property).
    tenant_name = options.tenant_property
    has_tenant = tenant_name in columns
    page_id = settings.id
    if settings.tenancy not in ("auto", "tenant", "shared", "sharedWithTenantRows"):
        raise PageDefinitionError("CRUD021", f"Page '{page_id}': tenancy '{settings.tenancy}' isn't one of auto, "
                                             "tenant, shared, sharedWithTenantRows.")
    tenancy = "none"
    if options.multi_tenancy:
        if settings.tenancy == "auto":
            tenancy = "tenant" if has_tenant else "none"
        elif settings.tenancy == "shared":
            tenancy = "shared"
        else:
            if not has_tenant:
                raise PageDefinitionError("CRUD021", f"Page '{page_id}' is tenancy '{settings.tenancy}', but "
                                                     f"'{entity.__name__}' has no '{tenant_name}'.")
            tenancy = settings.tenancy
    elif settings.tenancy != "auto":
        raise PageDefinitionError("CRUD021", f"Page '{page_id}' sets tenancy '{settings.tenancy}', but "
                                             "multi-tenancy isn't turned on (multi_tenancy=True).")
    tenant_property = find(tenant_name)
    if tenancy in ("tenant", "sharedWithTenantRows") and tenant_property is not None and tenant_property.field:
        raise PageDefinitionError("CRUD022", f"Page '{page_id}': '{tenant_name}' can't be a Field(); the engine "
                                             "sets the tenant.")

    # Soft delete (C#: DeleteMode, CRUD011).
    flag = options.soft_delete_flag
    has_flag = flag in columns and columns[flag].kind == "bool"
    mode = settings.delete if settings.delete != "auto" else options.default_delete_mode
    if mode == "soft" and not has_flag:
        raise PageDefinitionError("CRUD011", f"Page '{page_id}': delete is 'soft', but '{entity.__name__}' has no "
                                             f"bool '{flag}'.")
    is_soft = mode == "soft" or (mode == "auto" and has_flag)

    audit = {slot: name for slot, name in options.audit_fields.items() if name in columns}
    if settings.own_rows and "created_by" not in audit:
        raise PageDefinitionError("CRUD014", f"Page '{page_id}': own_rows needs "
                                             f"'{options.audit_fields['created_by']}' on '{entity.__name__}'.")
    for scope in settings.scope_by:
        if scope.property not in columns:
            raise PageDefinitionError("CRUD015", f"Page '{page_id}': ScopeBy('{scope.property}', ...) needs "
                                                 f"'{scope.property}' on '{entity.__name__}'.")

    # Default sort (CRUD006).
    default_sort = []
    for part in (settings.default_sort or key.name).split(","):
        bits = part.split()
        prop = find(bits[0]) if bits else None
        if prop is None:
            raise PageDefinitionError("CRUD006", f"Page '{page_id}': default_sort field "
                                                 f"'{bits[0] if bits else ''}' isn't a page property.")
        default_sort.append(Sort(prop.name, len(bits) > 1 and bits[1].lower() == "desc"))

    # Lookup text (CRUD007).
    if settings.lookup_text is not None:
        lookup_text = find(settings.lookup_text)
        if lookup_text is None or lookup_text.kind != "string":
            raise PageDefinitionError("CRUD007", f"Page '{page_id}': lookup_text '{settings.lookup_text}' must be a "
                                                 "text property.")
    else:
        first_text = next((p for p in properties if p.grid is not None and p.kind == "string"), None)
        lookup_text = find("name") or find("title") or first_text or key

    return PageMetadata(
        id=page_id,
        model=model,
        entity=entity,
        table=settings.table or (_table_name(model) if settings.entity is None else entity.__name__),
        title=settings.title or page_id,
        item_title=settings.item_title or settings.title or page_id,
        group=settings.group,
        permission=settings.permission or page_id,
        api_read_only=settings.api_read_only,
        tenancy=tenancy,
        tenant_property=tenant_name if tenancy != "none" and has_tenant else None,
        is_soft_delete=is_soft,
        soft_delete_flag=flag if is_soft else None,
        key=key,
        properties=properties,
        default_sort=default_sort,
        lookup_text=lookup_text,
        own_rows=settings.own_rows,
        scope_by=list(settings.scope_by),
        row_actions=list(settings.row_actions),
        audit=audit,
        columns=columns,
    )
