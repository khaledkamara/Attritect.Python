"""Callers, tenants, permissions and row and field access (C#: ICrudUser, ITenantContext, ClaimsPermissionProvider,
CrudAccess)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Protocol

from . import values as V
from .errors import CrudForbiddenError, CrudValidationError
from .predicate import Predicate

if TYPE_CHECKING:
    from .metadata import PageMetadata


@dataclass(frozen=True)
class CrudUser:
    """The caller. ``id`` is None for anonymous callers. ``claims`` holds values by type, e.g.
    ``{"permission": ["crud:pools:view"], "tenant": ["1"], "branch_id": ["3", "4"]}``."""

    id: str | None
    roles: tuple[str, ...] | list[str] = ()
    claims: dict[str, list[str]] = field(default_factory=dict)

    @staticmethod
    def anonymous() -> CrudUser:
        return CrudUser(None)

    def has_role(self, role: str | None) -> bool:
        return role is not None and role in self.roles

    def claim(self, type: str) -> list[str]:
        return list(self.claims.get(type, []))


@dataclass(frozen=True)
class TenantContext:
    """The active tenant (C#: ITenantContext). ``tenant_id`` None means none; ``is_host`` manages shared data and may
    act without a tenant."""

    tenant_id: int | str | None = None
    is_host: bool = False

    @staticmethod
    def none() -> TenantContext:
        return TenantContext()

    @staticmethod
    def resolve(user: CrudUser, requested: str | None, tenant_claim_type: str = "tenant",
                host_role: str | None = "host") -> TenantContext:
        """Picks the active tenant (C#: HttpTenantContext). A requested tenant (e.g. an X-Tenant header) must be one
        of the caller's memberships unless they are host: a forged tenant is a 403. With no request, a single
        membership is used. Numeric ids become ints."""
        if user.id is None:
            return TenantContext.none()
        is_host = user.has_role(host_role)
        memberships = list(dict.fromkeys(user.claim(tenant_claim_type)))
        requested = requested.strip() if requested is not None else None
        if requested:
            if not is_host and not any(m.lower() == requested.lower() for m in memberships):
                raise CrudForbiddenError(f"You don't belong to tenant '{requested}'.")
            active: Any = requested
        else:
            active = memberships[0] if len(memberships) == 1 else None
        if isinstance(active, str) and re.fullmatch(r"\d+", active):
            active = int(active)
        return TenantContext(active, is_host)


class PermissionProvider(Protocol):
    """Decides whether the caller may do an action on a page (C#: ICrudPermissionProvider)."""

    def is_allowed(self, permission: str, action: str) -> bool:
        """``action``: "view", "create", "update", "delete", "restore" or "purge"."""
        ...

    def is_allowed_right(self, permission: str, right: str) -> bool:
        """A named right, e.g. "all" (row rules) or "salary:view" (restricted fields). Exact claims only."""
        ...


class ClaimsPermissionProvider:
    """Deny-by-default permissions from the caller's claims (C#: ClaimsPermissionProvider): an action needs
    crud:{page}:{action}, crud:{page}:* or crud:*, or the host role. Anonymous callers get nothing."""

    def __init__(self, user: CrudUser, permission_claim_type: str = "permission", host_role: str | None = "host",
                 purge_needs_explicit_permission: bool = True) -> None:
        self.user = user
        self.host_role = host_role
        self.purge_needs_explicit_permission = purge_needs_explicit_permission
        self.granted = {claim.lower() for claim in user.claim(permission_claim_type)}

    def is_allowed(self, permission: str, action: str) -> bool:
        if self.user.id is None:
            return False
        if self.user.has_role(self.host_role):
            return True
        candidates = [f"crud:{permission}:{action}"]
        if not (action == "purge" and self.purge_needs_explicit_permission):
            candidates += [f"crud:{permission}:*", "crud:*"]
        return any(c.lower() in self.granted for c in candidates)

    def is_allowed_right(self, permission: str, right: str) -> bool:
        if self.user.id is None:
            return False
        return self.user.has_role(self.host_role) or f"crud:{permission}:{right}".lower() in self.granted


class AllowAllPermissionProvider:
    """Allows everything (C#: AllowAllPermissionProvider). For tests and prototypes; never in production."""

    def is_allowed(self, permission: str, action: str) -> bool:
        return True

    def is_allowed_right(self, permission: str, right: str) -> bool:
        return True


@dataclass(frozen=True)
class RowRuleContext:
    """What a custom row rule sees (C#: ICrudRowRule<TEntity>)."""

    page: PageMetadata
    user: CrudUser
    tenant: TenantContext


RowRule = Callable[[RowRuleContext], "Predicate | None"]


@dataclass
class FieldAccess:
    hidden: set[str]
    read_only: set[str]


class CrudAccess:
    """Field and row access for one request (C#: CrudAccess). Restricted fields need crud:{page}:{name}:view/edit;
    row rules (own_rows, ScopeBy, custom rules) apply on every read and write unless the caller has
    crud:{page}:all."""

    def __init__(self, permissions: PermissionProvider, user: CrudUser, tenant: TenantContext,
                 row_rules: dict[type, list[RowRule]]) -> None:
        self.permissions = permissions
        self.user = user
        self.tenant = tenant
        self.row_rules = row_rules
        self._fields: dict[str, FieldAccess] = {}
        self._rows: dict[str, Predicate | None] = {}

    def field_access(self, page: PageMetadata) -> FieldAccess:
        if page.id in self._fields:
            return self._fields[page.id]
        access = FieldAccess(set(), set())
        for p in page.properties:
            if p.restriction is None:
                continue
            view = self.permissions.is_allowed_right(page.permission, f"{p.restriction}:view")
            edit = view and self.permissions.is_allowed_right(page.permission, f"{p.restriction}:edit")
            if not view:
                access.hidden.add(p.name)
            if not edit:
                access.read_only.add(p.name)
        self._fields[page.id] = access
        return access

    def _rules(self, page: PageMetadata) -> list:
        """Row rules registered for the entity class, or for the page model (pages with no entity class)."""
        rules = list(self.row_rules.get(page.entity, []))
        if page.model is not page.entity:
            rules += self.row_rules.get(page.model, [])
        return rules

    def has_row_rules(self, page: PageMetadata) -> bool:
        return page.own_rows or bool(page.scope_by) or bool(self._rules(page))

    def row_filter(self, page: PageMetadata) -> Predicate | None:
        if page.id in self._rows:
            return self._rows[page.id]
        result: Predicate | None = None
        if self.has_row_rules(page) and not self.permissions.is_allowed_right(page.permission, "all"):
            parts: list[Predicate] = []
            if page.own_rows:
                created_by = page.audit["created_by"]
                column = page.columns[created_by]
                user_id = None if self.user.id is None else V.from_text(self.user.id, column.kind, column.enum)
                parts.append(Predicate.false() if user_id is None else Predicate.eq(created_by, user_id))
            for scope in page.scope_by:
                column = page.columns[scope.property]
                found = []
                for claim in self.user.claim(scope.claim_type):
                    for part in claim.split(","):
                        value = V.from_text(part.strip(), column.kind, column.enum) if part.strip() else None
                        if value is not None:
                            found.append(value)
                parts.append(Predicate.in_(scope.property, found) if found else Predicate.false())
            for rule in self._rules(page):
                custom = rule(RowRuleContext(page, self.user, self.tenant))
                if custom is not None:
                    parts.append(custom)
            result = Predicate.and_(*parts) if parts else None
        self._rows[page.id] = result
        return result

    def ensure_not_probing(self, page: PageMetadata, filter_keys: list[str], sort_fields: list[str]) -> None:
        """Rejects filters and sorts on fields the caller can't see (C#: EnsureNotProbingHiddenFields)."""
        hidden = {V.norm(name) for name in self.field_access(page).hidden}
        if not hidden:
            return
        for key in filter_keys:
            name = key.split(".")[0]
            if V.norm(name) in hidden:
                raise CrudValidationError(key, f"You can't filter on '{name}'.")
        for name in sort_fields:
            if V.norm(name) in hidden:
                raise CrudValidationError("sort", f"You can't sort on '{name}'.")
