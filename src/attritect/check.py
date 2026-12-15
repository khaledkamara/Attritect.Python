"""Runs the startup checks in CI (C#: the CRUD0xx analyzers): ``attritect-check module:engine``.

The target is a module and a name in it: an engine, or a function that returns one. Exit code 0 prints the pages;
1 prints the broken rule, e.g. "CRUD003: Property 'nmae': 'Pool' has no 'nmae'."
"""

from __future__ import annotations

import importlib
import os
import sys

from .engine import CrudEngine
from .errors import PageDefinitionError


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or ":" not in args[0]:
        print("Usage: attritect-check module:engine   (an engine, or a function that returns one)", file=sys.stderr)
        return 2
    module_name, _, name = args[0].partition(":")
    sys.path.insert(0, os.getcwd())
    try:
        target = getattr(importlib.import_module(module_name), name)
        engine = target() if callable(target) and not isinstance(target, CrudEngine) else target
        if not isinstance(engine, CrudEngine):
            print(f"'{args[0]}' isn't a CrudEngine.", file=sys.stderr)
            return 2
        engine.verify()
    except PageDefinitionError as error:
        print(error, file=sys.stderr)
        return 1
    print("OK: " + ", ".join(page.id for page in engine.registry.all()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
