"""v3's step-3 pin holds (draft §6 step 3): every pinned file still has its pinned sha256,
and the pinned set is exactly the computed closure (entry points, their transitive `app.*`
imports, the configs and the migrations). A failure means a pinned file changed, or a new
import joined the closure, after the pin: re-take the pin with its reason on #132 before
step 7, or revert the change."""

import hashlib
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[3]
V3 = ROOT / "docs" / "research" / "m04-protocol-v3"
PINS: dict[str, str] = runpy.run_path(str(V3 / "step3_pins.py"))["STEP3_PINNED"]


@pytest.mark.parametrize("path", sorted(PINS))
def test_the_pinned_file_is_unchanged(path: str) -> None:
    assert hashlib.sha256((ROOT / path).read_bytes()).hexdigest() == PINS[path]


def test_the_pin_is_exactly_the_computed_closure() -> None:
    closure = runpy.run_path(str(V3 / "pin_closure.py"))["pinned_paths"]()
    assert set(PINS) == set(closure)


def test_a_relative_import_fails_the_closure(tmp_path: Path) -> None:
    """The closure follows absolute `app.*` imports only, so it refuses a relative one rather
    than silently leaving its target unpinned."""
    closure = runpy.run_path(str(V3 / "pin_closure.py"))
    f = tmp_path / "rel.py"
    f.write_text("from .x import y\n", encoding="utf-8")
    with pytest.raises(ValueError, match="relative import"):
        closure["_imports"](f)


@pytest.mark.parametrize("call", ["importlib.import_module('app.x')", "__import__('app.x')"])
def test_a_dynamic_import_fails_the_closure(tmp_path: Path, call: str) -> None:
    closure = runpy.run_path(str(V3 / "pin_closure.py"))
    f = tmp_path / "dyn.py"
    f.write_text(f"import importlib\n{call}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="dynamic import"):
        closure["_imports"](f)


def test_main_prints_the_pinned_digests(capsys: pytest.CaptureFixture[str]) -> None:
    """The documented regeneration path reproduces `STEP3_PINNED` line for line."""
    runpy.run_path(str(V3 / "pin_closure.py"), run_name="__main__")
    printed = capsys.readouterr().out.splitlines()
    assert printed == [f'    "{p}": "{d}",' for p, d in sorted(PINS.items())]


def test_the_guard_is_pinned() -> None:
    assert {"docs/research/m04-protocol-v3/pin_closure.py",
            "tests/unit/validation/test_protocol_v3_pins.py"} <= set(PINS)  # fmt: skip


def test_an_in_repo_import_outside_app_fails_the_closure(tmp_path: Path) -> None:
    closure = runpy.run_path(str(V3 / "pin_closure.py"))
    (tmp_path / "helper.py").write_text("X = 1\n", encoding="utf-8")
    f = tmp_path / "uses_helper.py"
    f.write_text("import helper\n", encoding="utf-8")
    with pytest.raises(ValueError, match="outside app"):
        closure["_imports"](f)


def test_a_function_level_import_is_followed(tmp_path: Path) -> None:
    closure = runpy.run_path(str(V3 / "pin_closure.py"))
    f = tmp_path / "late.py"
    f.write_text("def g():\n    from app.core.time import utc_iso\n    return utc_iso\n",
                 encoding="utf-8")  # fmt: skip
    got = {p.relative_to(ROOT).as_posix() for p in closure["_imports"](f)}
    assert "backend/app/core/time.py" in got


@pytest.mark.parametrize(
    "line", ["import backend.app.core.time", "from scripts import walkforward"]
)
def test_a_repo_root_package_import_fails_the_closure(tmp_path: Path, line: str) -> None:
    """`app` is reached as `app.*` only; any other path into the repo is refused."""
    closure = runpy.run_path(str(V3 / "pin_closure.py"))
    f = tmp_path / "other.py"
    f.write_text(line + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match="outside app"):
        closure["_imports"](f)


def test_the_dependency_lock_is_pinned() -> None:
    assert {"uv.lock", "pyproject.toml"} <= set(PINS)
