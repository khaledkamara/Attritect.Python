"""Page events and behaviors (C#: CrudPageEvents<TModel>, the event classes, ICrudBehavior<TModel>)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable

from .predicate import Predicate

if TYPE_CHECKING:
    from .query import PagedResult, PageQuery


class PageEvent:
    """A page event. ``model`` is the page model object; change it in a "before" event to change what is saved."""

    def __init__(self, page: str, id: Any = None, model: Any = None) -> None:
        self.page = page
        self.id = id
        self.model = model


class BeforePageEvent(PageEvent):
    """A "before" event: it can stop the operation with cancel() or add_error()."""

    def __init__(self, page: str, id: Any = None, model: Any = None) -> None:
        super().__init__(page, id, model)
        self.canceled = False
        self.cancel_message: str | None = None
        self.errors: dict[str, list[str]] = {}

    def cancel(self, reason: str) -> None:
        """Stops the operation. Reads answer 403, writes 409 (as in C#)."""
        self.canceled = True
        self.cancel_message = reason

    def add_error(self, field: str, message: str) -> None:
        """Adds a field error; all errors come back together as one 400. ``field`` may be the attribute or JSON name."""
        self.errors.setdefault(field, []).append(message)


class Listing(BeforePageEvent):
    def __init__(self, page: str, query: PageQuery) -> None:
        super().__init__(page)
        self.query = query
        self.filters: list[Predicate] = []
        self.accepted_filters: set[str] = set()

    def add_filter(self, predicate: Predicate) -> None:
        """Adds a filter to the query (entity attribute names). C#: AddFilter(expression)."""
        self.filters.append(predicate)

    def accept_filter(self, key: str) -> None:
        """Lets an f.{key} filter through that isn't a search field; handle it with add_filter(). C#: AcceptFilter."""
        self.accepted_filters.add(key.lower())


class Listed(PageEvent):
    def __init__(self, page: str, query: PageQuery, result: PagedResult) -> None:
        super().__init__(page)
        self.query = query
        self.result = result


class Viewing(BeforePageEvent):
    pass


class Viewed(PageEvent):
    pass


class Validating(BeforePageEvent):
    """Runs after the attribute rules, on create and update. Add business-rule errors with add_error()."""

    @property
    def is_new(self) -> bool:
        return self.id is None


class Creating(BeforePageEvent):
    pass


class Created(PageEvent):
    pass


class Updating(BeforePageEvent):
    def __init__(self, page: str, id: Any, model: Any, original: Any) -> None:
        super().__init__(page, id, model)
        self.original = original  # the row as it is stored now, as a page model


class Updated(PageEvent):
    pass


class Deleting(BeforePageEvent):
    pass


class Deleted(PageEvent):
    pass


class Restoring(BeforePageEvent):
    pass


class Restored(PageEvent):
    pass


class Purging(BeforePageEvent):
    pass


class Purged(PageEvent):
    pass


class CrudPageEvents:
    """Business rules of one page (C#: CrudPageEvents<TModel>). Override the methods you need and register with
    ``engine.add_events(PoolModel, PoolEvents())``. ``e.model`` is the page model object."""

    order = 0  # lower runs first

    def on_listing(self, e: Listing) -> None: ...
    def on_listed(self, e: Listed) -> None: ...
    def on_viewing(self, e: Viewing) -> None: ...
    def on_viewed(self, e: Viewed) -> None: ...
    def on_validating(self, e: Validating) -> None: ...
    def on_creating(self, e: Creating) -> None: ...
    def on_created(self, e: Created) -> None: ...
    def on_updating(self, e: Updating) -> None: ...
    def on_updated(self, e: Updated) -> None: ...
    def on_deleting(self, e: Deleting) -> None: ...
    def on_deleted(self, e: Deleted) -> None: ...
    def on_restoring(self, e: Restoring) -> None: ...
    def on_restored(self, e: Restored) -> None: ...
    def on_purging(self, e: Purging) -> None: ...
    def on_purged(self, e: Purged) -> None: ...


@dataclass(frozen=True)
class Operation:
    """The operation a behavior wraps: page id, action ("view", "create", ...), name ("list", "get", ...), args."""

    page: str
    action: str
    name: str
    args: tuple[Any, ...] = field(default_factory=tuple)


class CrudBehavior:
    """Code around every operation of every page (C#: ICrudBehavior<TModel>), e.g. logging, timing or a transaction.
    A plain function ``(operation, next) -> result`` works too."""

    def around(self, operation: Operation, next: Callable[[], Any]) -> Any:
        return next()
