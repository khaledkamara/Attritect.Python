"""Attritect for Python: one decorated class per screen, one generic engine with deny-by-default permissions,
tenant isolation, row rules, validation and a page schema. A port of the C# library."""

from .attributes import (
    EmptyWhen, Email, Field, Filter, Grid, Key, Lookup, MaxLength, MinLength, Pattern, Range, Required, RequiredWhen, Restricted,
    RowAction, Rule, SafeText, ScopeBy, Search, ServerSet, SetOnCreate, Unique, crud_page,
)
from .engine import CrudEngine, CrudService, CrudSession
from .errors import (
    CrudConflictError, CrudError, CrudForbiddenError, CrudNotFoundError, CrudValidationError, PageDefinitionError,
)
from .events import (
    BeforePageEvent, Created, Creating, CrudBehavior, CrudPageEvents, Deleted, Deleting, Listed, Listing, Operation,
    PageEvent, Purged, Purging, Restored, Restoring, Updated, Updating, Validating, Viewed, Viewing,
)
from .metadata import PageMetadata, PropertyMetadata
from .options import CrudEngineOptions
from .predicate import Predicate, normalize_arabic
from .query import PagedResult, PageQuery, Sort
from .security import (
    AllowAllPermissionProvider, ClaimsPermissionProvider, CrudUser, PermissionProvider, RowRuleContext,
    TenantContext,
)
from .sqlite import SqliteStore
from .store import CrudStore, InMemoryStore

__all__ = [
    "AllowAllPermissionProvider", "BeforePageEvent", "ClaimsPermissionProvider", "Created", "Creating",
    "CrudBehavior", "CrudConflictError", "CrudEngine", "CrudEngineOptions", "CrudError", "CrudForbiddenError",
    "CrudNotFoundError", "CrudPageEvents", "CrudService", "CrudSession", "CrudStore", "CrudUser",
    "CrudValidationError", "Deleted", "Deleting", "Email", "EmptyWhen", "Field", "Filter", "Grid", "InMemoryStore", "Key",
    "Listed", "Listing", "Lookup", "MaxLength", "MinLength", "Operation", "PageDefinitionError", "PageEvent",
    "PageMetadata", "PageQuery", "PagedResult", "Pattern", "Predicate", "PermissionProvider", "PropertyMetadata",
    "Purged", "Purging", "Range", "Required", "RequiredWhen", "Restored", "Restoring", "Restricted", "RowAction", "RowRuleContext",
    "Rule", "SafeText", "ScopeBy", "Search", "ServerSet", "SetOnCreate", "Sort", "SqliteStore", "TenantContext", "Unique",
    "Updated", "Updating", "Validating", "Viewed", "Viewing", "crud_page", "normalize_arabic",
]
