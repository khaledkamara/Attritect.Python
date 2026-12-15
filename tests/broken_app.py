"""A broken app for the check command's test."""

from attritect import CrudEngine, InMemoryStore

from .fixtures import BadSort


def engine() -> CrudEngine:
    return CrudEngine(InMemoryStore()).add_pages(BadSort)
