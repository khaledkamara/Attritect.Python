"""Rule validation (C#: DataAnnotations plus [SafeText]); messages follow the C# library's wording."""

from __future__ import annotations

import re
from typing import Any

from .attributes import Email, MaxLength, MinLength, Pattern, Range, Required, SafeText
from .metadata import PropertyMetadata
from .values import is_number

SAFE_TEXT_PATTERN = "^[^<>]*$"
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _number(value: float) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


def validate(p: PropertyMetadata, value: Any) -> list[str]:
    """The property's error messages."""
    errors = []
    label = p.label
    for rule in p.rules:
        error = None
        if isinstance(rule, Required):
            if value is None or (isinstance(value, str) and value.strip() == ""):
                error = rule.message or f"{label} is required."
        elif isinstance(rule, MaxLength):
            if isinstance(value, str) and len(value) > rule.length:
                error = rule.message or f"{label} must be at most {rule.length} characters."
        elif isinstance(rule, MinLength):
            if isinstance(value, str) and len(value) < rule.length:
                error = rule.message or f"{label} must be at least {rule.length} characters."
        elif isinstance(rule, Range):
            if is_number(value) and not rule.min <= value <= rule.max:
                error = rule.message or f"{label} must be between {_number(rule.min)} and {_number(rule.max)}."
        elif isinstance(rule, SafeText):
            if isinstance(value, str) and (len(value) > rule.max_length or "<" in value or ">" in value):
                error = rule.message or (f"{label} must be at most {rule.max_length} characters and must not "
                                         "contain angle brackets.")
        elif isinstance(rule, Pattern):
            if isinstance(value, str) and value != "" and not re.fullmatch(rule.regex, value):
                error = rule.message or f"{label} isn't in the right format."
        elif isinstance(rule, Email):
            if isinstance(value, str) and value != "" and not _EMAIL.match(value):
                error = rule.message or f"{label} isn't a valid email address."
        if error is not None:
            errors.append(error)
    return errors


def is_required(p: PropertyMetadata) -> bool:
    return any(isinstance(rule, Required) for rule in p.rules)


def max_length(p: PropertyMetadata) -> int | None:
    for rule in p.rules:
        if isinstance(rule, MaxLength):
            return rule.length
        if isinstance(rule, SafeText):
            return rule.max_length
    return None


def pattern(p: PropertyMetadata) -> str | None:
    """The pattern for UIs."""
    if any(isinstance(rule, SafeText) for rule in p.rules):
        return SAFE_TEXT_PATTERN
    return next((rule.regex for rule in p.rules if isinstance(rule, Pattern)), None)
