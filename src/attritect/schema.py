"""The JSON page schema any UI can render (C#: PageSchema, PageSchemaBuilder): columns, search, fields, lookups,
permissions, row actions and default sort."""

from __future__ import annotations

from typing import Any, Callable

from . import validation
from . import values as V
from .metadata import PageMetadata, PropertyMetadata
from .security import FieldAccess


def _input(p: PropertyMetadata, explicit: str = "auto") -> str:
    if explicit != "auto":
        return explicit
    if p.lookup is not None or p.kind == "enum":
        return "select"
    return {"int": "number", "float": "number", "bool": "checkbox", "date": "date"}.get(p.kind, "text")


def _type(p: PropertyMetadata) -> str:
    return {"int": "number", "float": "number", "bool": "boolean", "enum": "string"}.get(p.kind, p.kind)


def _choices(p: PropertyMetadata) -> list[dict[str, Any]] | None:
    if p.enum is None:
        return None
    return [{"value": m.value, "text": V.humanize(m.name)} for m in p.enum]


def _clean(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if v is not None}


def build(page: PageMetadata, access: FieldAccess, permissions: dict[str, bool], lookups: dict[str, dict[str, Any]],
          case_insensitive: bool, dump: Callable[[Any], Any]) -> dict[str, Any]:
    visible = [p for p in page.properties if p.name not in access.hidden]

    columns = []
    for p in sorted((p for p in visible if p.grid), key=lambda p: (p.grid.order, p.index)):  # type: ignore[union-attr]
        columns.append(_clean({"name": p.json_name, "title": p.grid.title or p.label, "type": _type(p),
                               "sortable": p.grid.sortable or p.is_key, "format": p.grid.format}))
    search = []
    for p in (p for p in visible if p.search):
        s = p.search
        ignore_case = (s.case == "insensitive" or (s.case == "default" and case_insensitive)) if p.is_text else None
        search.append(_clean({"name": p.json_name, "label": s.label or p.label, "op": s.op, "input": _input(p),
                              "type": _type(p), "ignoreCase": ignore_case, "choices": _choices(p)}))
    fields = []
    for p in sorted((p for p in visible if p.field), key=lambda p: (p.field.order, p.index)):  # type: ignore[union-attr]
        fields.append(_clean({
            "name": p.json_name, "label": p.label, "input": _input(p, p.field.type), "type": _type(p),
            "required": validation.is_required(p), "maxLength": validation.max_length(p),
            "pattern": validation.pattern(p), "unique": p.unique is not None, "placeholder": p.field.placeholder,
            "readOnly": p.name in access.read_only, "default": dump(p.default), "choices": _choices(p),
            "lookup": lookups.get(p.name),
        }))
    names = {p.name: p.json_name for p in page.properties}
    return _clean({
        "schemaVersion": 1,
        "page": page.id,
        "title": page.title,
        "itemTitle": page.item_title,
        "group": page.group,
        "key": page.key.json_name,
        "permissions": permissions,
        "softDelete": page.is_soft_delete,
        "columns": columns,
        "search": search,
        "fields": fields,
        "rowActions": [_clean({"id": a.id, "label": a.label or a.id, "icon": a.icon, "navigate": a.navigate,
                               "enabledBy": a.enabled_by}) for a in page.row_actions],
        "defaultSort": [{"name": names[s.field], "dir": "desc" if s.descending else "asc"} for s in page.default_sort],
    })
