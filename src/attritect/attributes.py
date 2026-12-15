"""Markers that describe a page model (C#: the attributes on a page model).

Property markers go in ``typing.Annotated``; page settings go in ``@crud_page``::

    @crud_page("pools", entity=Pool, default_sort="name")
    class PoolModel:
        id: int = 0
        name: Annotated[str, Grid(sortable=True), Search("contains"), Field(), Required(), SafeText(100)] = ""
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, TypeVar

T = TypeVar("T", bound=type)


@dataclass(frozen=True)
class Grid:
    """A list column. C#: [Grid]."""

    title: str | None = None
    order: int = 0
    sortable: bool = False
    format: str | None = None


@dataclass(frozen=True)
class Field:
    """A form field. Only fields are written from a request, which prevents over-posting. C#: [Field].

    ``type``: "auto", "text", "textarea", "number", "date", "datetime", "checkbox", "select" or "hidden".
    """

    label: str | None = None
    type: str = "auto"
    order: int = 0
    placeholder: str | None = None


SEARCH_OPS = ("eq", "notEq", "contains", "startsWith", "gt", "gte", "lt", "lte", "between", "in", "isNull")


@dataclass(frozen=True)
class Search:
    """Searchable with an operator; filter values arrive as ``f.{name}``. C#: [Search(Op.Contains)].

    ``op``: one of SEARCH_OPS. ``case``: "default", "sensitive" or "insensitive".
    ``normalization``: "default", "none" or "arabic".
    """

    op: str = "eq"
    label: str | None = None
    case: str = "default"
    normalization: str = "default"


@dataclass(frozen=True)
class Key:
    """The page key. A property named ``id`` is the key when nothing is marked. C#: [Key]."""


@dataclass(frozen=True)
class ServerSet:
    """Only the server sets it (page events); what callers send is ignored. C#: [ServerSet]."""


@dataclass(frozen=True)
class Restricted:
    """Sensitive: seeing needs crud:{page}:{name}:view, changing crud:{page}:{name}:edit. C#: [Restricted("salary")]."""

    name: str


@dataclass(frozen=True)
class Lookup:
    """A foreign key chosen from another page; it must be a row the caller can see there. C#: [Lookup(typeof(CityModel))].

    ``page`` is the other page model class, or its page id.
    """

    page: Any
    preload: bool = False


@dataclass(frozen=True)
class Unique:
    """Unique within the page's table, per tenant by default. ``within`` names a property that scopes it (unique per
    course). ``when`` is a property and its values, ("status", "Pending", "Active"): the rule applies only while the row
    has one of them, and only rows that have one count. C#: [Unique]."""

    per_tenant: bool = True
    within: str | None = None
    when: tuple[Any, ...] = ()
    message: str | None = None


@dataclass(frozen=True)
class Filter:
    """A fixed filter always applied (property equals value). Several on one property are ORed. C#: [Filter]."""

    value: Any


class Rule:
    """A validation rule (C# DataAnnotations). Rules skip None values except Required."""


@dataclass(frozen=True)
class Required(Rule):
    """Not None and not blank text. C#: [Required]."""

    message: str | None = None


@dataclass(frozen=True)
class MaxLength(Rule):
    """At most ``length`` characters. C#: [MaxLength]."""

    length: int
    message: str | None = None


@dataclass(frozen=True)
class MinLength(Rule):
    """At least ``length`` characters. C#: [MinLength]."""

    length: int
    message: str | None = None


@dataclass(frozen=True)
class Range(Rule):
    """A number from ``min`` to ``max``. C#: [Range]."""

    min: float
    max: float
    message: str | None = None


@dataclass(frozen=True)
class SafeText(Rule):
    """Text up to ``max_length`` characters with no angle brackets. C#: [SafeText(100)]."""

    max_length: int
    message: str | None = None


@dataclass(frozen=True)
class Pattern(Rule):
    """Matches a regular expression such as r"^[A-Z]{3}$" (the whole value must match). C#: [RegularExpression]."""

    regex: str
    message: str | None = None


@dataclass(frozen=True)
class Email(Rule):
    """A valid email address; empty values are left to Required. C#: [EmailAddress]."""

    message: str | None = None


@dataclass(frozen=True, init=False)
class RequiredWhen(Rule):
    """Required while another property has one of the values: RequiredWhen("access", "Paid")."""

    field: str
    values: tuple[Any, ...]
    message: str | None = None

    def __init__(self, field: str, *values: Any, message: str | None = None) -> None:
        object.__setattr__(self, "field", field)
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "message", message)


@dataclass(frozen=True, init=False)
class EmptyWhen(Rule):
    """Must be empty (None or blank) while another property has one of the values: EmptyWhen("access", "Free")."""

    field: str
    values: tuple[Any, ...]
    message: str | None = None

    def __init__(self, field: str, *values: Any, message: str | None = None) -> None:
        object.__setattr__(self, "field", field)
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "message", message)


@dataclass(frozen=True)
class SetOnCreate:
    """The value every new row gets, whatever the request sends: SetOnCreate(Status.DRAFT). With Field() the
    property is still editable on update; without it the property is server-set."""

    value: Any


@dataclass(frozen=True)
class RowAction:
    """An extra action on each row, described in the schema. C#: [RowAction]."""

    id: str
    label: str | None = None
    icon: str | None = None
    navigate: str | None = None
    enabled_by: str | None = None


@dataclass(frozen=True)
class ScopeBy:
    """Users see and change only rows whose property is one of their claim values. C#: [ScopeBy]."""

    property: str
    claim_type: str


@dataclass(frozen=True)
class CrudPage:
    """The page settings ``@crud_page`` stores on the model class as ``__crud_page__``. C#: [CrudPage]."""

    id: str
    entity: Any
    table: str | None = None
    title: str | None = None
    item_title: str | None = None
    group: str | None = None
    permission: str | None = None
    default_sort: str | None = None
    lookup_text: str | None = None
    tenancy: str = "auto"
    delete: str = "auto"
    api_read_only: bool = False
    own_rows: bool = False
    scope_by: tuple[ScopeBy, ...] = ()
    row_actions: tuple[RowAction, ...] = ()


def crud_page(
    id: str,
    *,
    entity: Any = None,
    table: str | None = None,
    title: str | None = None,
    item_title: str | None = None,
    group: str | None = None,
    permission: str | None = None,
    default_sort: str | None = None,
    lookup_text: str | None = None,
    tenancy: str = "auto",
    delete: str = "auto",
    api_read_only: bool = False,
    own_rows: bool = False,
    scope_by: list[ScopeBy] | tuple[ScopeBy, ...] = (),
    row_actions: list[RowAction] | tuple[RowAction, ...] = (),
) -> Callable[[T], T]:
    """Marks a class as a page model. C#: [CrudPage("pools", Entity = typeof(Pool))].

    ``entity``: the stored class. Leave it out to store the model's own attributes, plus the tenant column, the
    soft-delete flag (delete="soft") and the audit columns. ``table``: defaults to the entity's class name, or to the
    model's name without "Model" when there is no entity ("CourseModel" -> "Course").
    ``default_sort``: "name" or "name desc, id"; defaults to the key.
    ``tenancy``: "auto", "tenant", "shared" or "sharedWithTenantRows".
    ``delete``: "auto" (soft when the entity has the flag), "hard" or "soft".
    ``own_rows``: users see and change only the rows they created, unless they have crud:{page}:all. C#: [OwnRows].
    """

    settings = CrudPage(
        id, entity, table, title, item_title, group, permission, default_sort, lookup_text, tenancy, delete,
        api_read_only, own_rows, tuple(scope_by), tuple(row_actions),
    )

    def mark(cls: T) -> T:
        cls.__crud_page__ = settings  # type: ignore[attr-defined]
        return cls

    return mark
