"""The file set v3's step-3 pin must cover (draft §6 step 3), computed, not listed by hand.

`pinned_paths()` is:
- the entry points a counted v3 run, its export or its decision executes (`ENTRIES`);
- the transitive closure of every in-repo `app.*` module they import, at any depth and
  anywhere in a file (function-level imports included), with each package's `__init__.py`.
  The scan is static. A relative import, a call named `import_module` or `__import__`, or an
  absolute import of an in-repo module outside `app.*` raises rather than escaping the pin.
  Other `importlib` loading (`find_spec` plus `exec`, `spec_from_file_location`, `reload`)
  is not recognised; `storage/artifacts.py` uses `find_spec` to check an installed package,
  not to load repo code, and a new such use would need review; The entry
  points themselves are listed by hand (`ENTRIES`);
- the committed configs (`CONFIGS`), every migration (since `migrate` builds the store),
  the guard itself (`GUARDS`), and `uv.lock` with `pyproject.toml` (`DEPENDENCIES`).

`tests/unit/validation/test_protocol_v3_pins.py` asserts `set(STEP3_PINNED) ==
set(pinned_paths())`, so an import added later to a pinned path fails CI until the pin is
re-taken. Run `uv run python docs/research/m04-protocol-v3/pin_closure.py` to print the
digests for `step3_pins.py`.
"""

import ast
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
APP = ROOT / "backend" / "app"
V3 = "docs/research/m04-protocol-v3/"
ENTRIES = (
    "scripts/walkforward.py",
    "scripts/cross_subset.py",
    "scripts/cross_coverage.py",
    "scripts/histdata_import.py",
    "scripts/store_order_check.py",
    "scripts/viability.py",
    V3 + "positive_control.py",
    "backend/app/learning/v3_gates.py",
)
CONFIGS = tuple(V3 + n for n in ("b0s.json", "x1.json", "x1_debug.json", "aa.json",
                                 "aa2.json", "aa3.json"))  # fmt: skip
GUARDS = (V3 + "pin_closure.py", "tests/unit/validation/test_protocol_v3_pins.py")
DEPENDENCIES = ("uv.lock", "pyproject.toml")
"""The third-party versions (numpy, LightGBM and the rest), pinned so the numeric stack
cannot change between the pin and `V3_COMMIT` without failing CI."""
"""The rule that computes the pin and the test that enforces it, pinned too, so weakening
the guard after the pin is itself caught."""


def _module_file(dotted: str) -> Path | None:
    """The file of an `app.*` module, or None if `dotted` is not a module (an attribute)."""
    parts = dotted.split(".")[1:]
    base = APP.joinpath(*parts)
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    if (base / "__init__.py").is_file():
        return base / "__init__.py"
    return None


def _in_repo(top: str, importer: Path) -> bool:
    """Whether a top-level import name resolves to a file or package in this repo (next to
    the importer, or at the repo root) rather than to the standard library or a package."""
    for base in (importer.parent, ROOT, ROOT / "scripts"):
        if (base / f"{top}.py").is_file() or (base / top / "__init__.py").is_file():
            return True
    return (ROOT / top).is_dir()  # `backend` included: app.* is followed only as `app`


def _imports(path: Path) -> set[Path]:
    """The `app.*` module files `path` imports, with the packages that load on the way."""
    out: set[Path] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # followed nowhere, so refused rather than left unpinned
                raise ValueError(f"relative import in {path}: use an absolute app.* import")
            if node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute | ast.Name)
                and (node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id)
                in ("import_module", "__import__")):  # fmt: skip
            raise ValueError(f"dynamic import in {path}: the static closure cannot follow it")
        for name in names:
            if name != "app" and not name.startswith("app."):
                top = name.split(".")[0]
                if _in_repo(top, path):  # run, but not followed: refused, not left unpinned
                    raise ValueError(f"in-repo import {name!r} in {path} is outside app.*")
                continue
            parts = name.split(".")
            for i in range(1, len(parts) + 1):  # app, app.x, app.x.y: each package loads
                f = _module_file(".".join(parts[:i]))
                if f is not None:
                    out.add(f)
    return out


def pinned_paths() -> list[str]:
    seen: set[Path] = set()
    todo = [ROOT / e for e in ENTRIES]
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        todo.extend(_imports(f) - seen)
    migrations = sorted((ROOT / "migrations").glob("*.sql"))
    files = {p.relative_to(ROOT).as_posix() for p in (*seen, *migrations)}
    return sorted(files | set(CONFIGS) | set(GUARDS) | set(DEPENDENCIES))


def main() -> None:
    for p in pinned_paths():
        print(f'    "{p}": "{hashlib.sha256((ROOT / p).read_bytes()).hexdigest()}",')


if __name__ == "__main__":
    main()
