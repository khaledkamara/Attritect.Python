"""Errors the engine raises. The HTTP layer turns each into a problem response (C#: the Crud*Exception types)."""

from __future__ import annotations


class CrudError(Exception):
    """Base of the engine's request errors. ``status`` is the HTTP status it answers."""

    status = 500


class CrudValidationError(CrudError):
    """400: one or more field errors, all at once. ``errors`` maps a field to its messages."""

    status = 400

    def __init__(self, errors: dict[str, list[str]] | str, message: str | None = None) -> None:
        super().__init__("One or more validation errors occurred.")
        self.errors: dict[str, list[str]] = {errors: [message or ""]} if isinstance(errors, str) else errors


class CrudForbiddenError(CrudError):
    """403: the caller may not do this (permissions, tenants, row rules, a canceled read)."""

    status = 403


class CrudNotFoundError(CrudError):
    """404: no such row, or one the caller can't see."""

    status = 404


class CrudConflictError(CrudError):
    """409: the row is still used elsewhere, or a write event canceled the operation."""

    status = 409


class PageDefinitionError(Exception):
    """A page model breaks a startup rule. ``code`` is the rule, e.g. ``CRUD003``."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
