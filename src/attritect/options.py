"""Engine-wide settings (C#: CrudEngineOptions)."""

from __future__ import annotations

from dataclasses import dataclass, field

AUDIT_SLOTS = ("created_at", "created_by", "modified_at", "modified_by", "deleted_at", "deleted_by")


@dataclass
class CrudEngineOptions:
    """
    multi_tenancy: turn on tenant handling (C#: UseMultiTenancy).
    tenant_property: the entity attribute holding the tenant (C# default TenantId).
    soft_delete_flag: the entity's soft-delete flag (C# default IsDeleted).
    default_delete_mode: "auto" (soft when the entity has the flag), "hard" or "soft".
    case_insensitive_text: ignore case in text search and unique checks unless a property says otherwise.
    text_normalization: "none" or "arabic".
    enforce_permissions_in_service: check permissions in the service, not only over HTTP. C# defaults to False (its
        controllers check); this port defaults to True, so direct calls are deny-by-default too.
    purge_needs_explicit_permission: purge needs crud:{page}:purge exactly; wildcards don't grant it.
    audit_fields: entity attribute names for created_at, created_by, modified_at, modified_by, deleted_at,
        deleted_by. Slots the entity lacks are skipped.
    json_names: "camel" (C#'s default: length_meters is "lengthMeters" in JSON, filters, sorts and errors) or
        "python" (attribute names as they are).
    """

    multi_tenancy: bool = False
    tenant_property: str = "tenant_id"
    soft_delete_flag: str = "is_deleted"
    default_delete_mode: str = "auto"
    default_page_size: int = 20
    max_page_size: int = 100
    case_insensitive_text: bool = False
    text_normalization: str = "none"
    enforce_permissions_in_service: bool = True
    purge_needs_explicit_permission: bool = True
    audit_fields: dict[str, str] = field(default_factory=dict)
    json_names: str = "camel"

    def __post_init__(self) -> None:
        self.audit_fields = {slot: slot for slot in AUDIT_SLOTS} | self.audit_fields
