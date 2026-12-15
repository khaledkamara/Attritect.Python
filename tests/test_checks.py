"""The startup checks (C#: the analyzers). A broken page model fails at startup, or in CI with attritect-check."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from attritect import CrudEngine, InMemoryStore, PageDefinitionError

from . import fixtures as F

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("code, models", [
    ("CRUD001", [F.EntityNotAClass]),
    ("CRUD003", [F.UnmappedProperty]),
    ("CRUD004", [F.ContainsOnNumber]),
    ("CRUD005", [F.BadOperator]),
    ("CRUD002", [F.NoKey]),
    ("CRUD002", [F.TwoKeys]),
    ("CRUD006", [F.BadSort]),
    ("CRUD010", [F.SameA, F.SameB]),
    ("CRUD014", [F.OwnRowsWithoutCreatedBy]),
    ("CRUD018", [F.ServerSetField]),
    ("CRUD020", [F.Untyped]),
    ("CRUD020", [F.WrongType]),
    ("CRUD024", [F.NoDefault]),
    ("CRUD008", [F.LookupToNothing]),
    ("CRUD008", [F.NotAPage]),
])
def test_a_broken_page_fails_with_its_code(code, models):
    with pytest.raises(PageDefinitionError) as error:
        CrudEngine(InMemoryStore()).add_pages(*models).verify()
    assert error.value.code == code, str(error.value)
    assert str(error.value).startswith(f"{code}: ")


def test_soft_delete_and_key_are_read_from_the_entity_and_types():
    engine = CrudEngine(InMemoryStore()).add_pages(F.Fine).verify()
    page = engine.registry.get("ok")
    assert page.is_soft_delete
    assert (page.key.name, page.key.kind) == ("id", "int")


def run_check(target: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "attritect.check", target], cwd=ROOT, capture_output=True, text=True,
                          env={"PYTHONPATH": f"{ROOT / 'src'}:{ROOT}"})


def test_the_check_command_passes_the_sample_and_fails_a_broken_page():
    ok = run_check("examples.pools.app:engine")
    assert ok.returncode == 0, ok.stderr
    assert ok.stdout.strip() == "OK: cities, pools"
    broken = run_check("tests.broken_app:engine")
    assert broken.returncode == 1
    assert broken.stderr.startswith("CRUD006")
