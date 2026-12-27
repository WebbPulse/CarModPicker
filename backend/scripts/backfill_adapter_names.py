"""One-shot: insert ADAPTER_NAME: ClassVar[str] = '<slug>' into every concrete adapter subclass (CRAWL-02 / D-02).

Idempotent: if a module already has an ``ADAPTER_NAME`` class variable, it is
left untouched. Re-running the script on an already-backfilled tree is a no-op.

Reads the ``ADAPTER_REGISTRY = { "<slug>": ClassName, ... }`` mapping from
``backend/app/crawlers/adapters/__init__.py`` as the single source of truth for
each class's canonical slug (CR-1, PATTERNS.md). The ``generic`` -> GenericHtmlParser
entry is intentionally skipped -- ``generic.py`` lives at the adapters/ root and
is marked ``IS_FALLBACK=True`` rather than carrying an ADAPTER_NAME (per D-03).

Usage (run from backend/):
    python scripts/backfill_adapter_names.py
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

EXPECTED_ADAPTER_DECLARATIONS: int = 108

BACKEND_ROOT = Path(__file__).resolve().parent.parent
ADAPTERS_ROOT = BACKEND_ROOT / "app" / "crawlers" / "adapters"
INIT_PY = ADAPTERS_ROOT / "__init__.py"
TIER_DIRS = (
    ADAPTERS_ROOT / "tier0_http",
    ADAPTERS_ROOT / "tier1_tls",
    ADAPTERS_ROOT / "tier2_browser",
)

REGISTRY_ENTRY_RE = re.compile(r'\s*"([a-z0-9_\-]+)"\s*:\s*([A-Za-z_][A-Za-z0-9_]*)\s*,')


def read_registry_map() -> dict[str, str]:
    """Parse the hand-maintained ADAPTER_REGISTRY dict into a {ClassName: slug} map.

    GenericHtmlParser is excluded: it lives at the adapters/ root and is marked
    IS_FALLBACK=True rather than carrying an ADAPTER_NAME, per D-03.
    """
    source = INIT_PY.read_text(encoding="utf-8")
    class_to_slug: dict[str, str] = {}
    for m in REGISTRY_ENTRY_RE.finditer(source):
        slug, cls_name = m.group(1), m.group(2)
        if cls_name == "GenericHtmlParser":
            continue
        if cls_name in class_to_slug and class_to_slug[cls_name] != slug:
            print(
                f"ERROR: class {cls_name} mapped to both {class_to_slug[cls_name]!r} and {slug!r}",
                file=sys.stderr,
            )
            raise SystemExit(1)
        class_to_slug[cls_name] = slug
    return class_to_slug


def find_adapter_class(tree: ast.Module) -> ast.ClassDef | None:
    """Return the first ClassDef whose base list includes RetailerCrawlerAdapter."""
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        for base in node.bases:
            if isinstance(base, ast.Name) and base.id == "RetailerCrawlerAdapter":
                return node
    return None


def has_adapter_name(cls: ast.ClassDef) -> bool:
    """Return True if the class already declares an ADAPTER_NAME attribute."""
    for stmt in cls.body:
        if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.target.id == "ADAPTER_NAME":
            return True
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "ADAPTER_NAME":
                    return True
    return False


def first_body_line(cls: ast.ClassDef) -> int:
    """Return the 1-based line number of the first class-body statement to insert before.

    Skips a leading docstring (ast.Expr wrapping ast.Constant/str).
    """
    body = cls.body
    if not body:
        msg = f"class {cls.name} has empty body"
        raise RuntimeError(msg)
    first = body[0]
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
        if len(body) > 1:
            return body[1].lineno
        end = getattr(first, "end_lineno", first.lineno)
        return end + 1
    return first.lineno


def ensure_classvar_import(source: str) -> str:
    """Ensure ``ClassVar`` is imported from typing. Returns the (possibly modified) source."""
    tree = ast.parse(source)
    typing_imports = [node for node in tree.body if isinstance(node, ast.ImportFrom) and node.module == "typing"]

    if any(any(alias.name == "ClassVar" for alias in imp.names) for imp in typing_imports):
        return source

    lines = source.splitlines(keepends=True)
    if typing_imports:
        imp = typing_imports[0]
        line_no = imp.lineno - 1
        original = lines[line_no]
        m = re.match(r"^(\s*from typing import )(.+?)(\s*)$", original.rstrip("\n"))
        if m:
            prefix, names_part, _trailing = m.group(1), m.group(2), m.group(3)
            names = [n.strip() for n in names_part.split(",")]
            if "ClassVar" not in names:
                names.append("ClassVar")
                names = sorted(names)
                new_line = f"{prefix}{', '.join(names)}\n"
                lines[line_no] = new_line
                return "".join(lines)
        insert_at = imp.lineno
        lines.insert(insert_at, "from typing import ClassVar\n")
        return "".join(lines)

    import_nodes: list[ast.stmt] = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    if import_nodes:
        last_imp = import_nodes[-1]
        end = getattr(last_imp, "end_lineno", last_imp.lineno)
        lines.insert(end, "from typing import ClassVar\n")
        return "".join(lines)

    return "from typing import ClassVar\n" + source


def insert_adapter_name(path: Path, slug: str) -> tuple[bool, str]:
    """Insert ``ADAPTER_NAME: ClassVar[str] = "<slug>"`` into the first RetailerCrawlerAdapter subclass.

    Returns (changed, message).
    """
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    cls = find_adapter_class(tree)
    if cls is None:
        return False, f"{path.relative_to(BACKEND_ROOT)}: no RetailerCrawlerAdapter subclass found -- SKIP"
    if has_adapter_name(cls):
        return False, f"{path.relative_to(BACKEND_ROOT)}: ADAPTER_NAME already present -- SKIP"

    source = ensure_classvar_import(source)
    tree = ast.parse(source)
    cls = find_adapter_class(tree)
    if cls is None:
        msg = f"{path} has no adapter class after re-parsing"
        raise ValueError(msg)
    insert_line_1based = first_body_line(cls)
    insert_line_0based = insert_line_1based - 1

    lines = source.splitlines(keepends=True)
    target_line = lines[insert_line_0based]
    indent_match = re.match(r"^(\s*)", target_line)
    indent = indent_match.group(1) if indent_match else "    "

    new_line = f'{indent}ADAPTER_NAME: ClassVar[str] = "{slug}"\n'
    lines.insert(insert_line_0based, new_line)
    path.write_text("".join(lines), encoding="utf-8")
    return True, f'{path.relative_to(BACKEND_ROOT)}: inserted ADAPTER_NAME="{slug}" at line {insert_line_1based}'


def count_adapter_name_declarations() -> int:
    """Count lines declaring ADAPTER_NAME across all tier*/ adapter modules."""
    pattern = re.compile(r"^\s*ADAPTER_NAME\s*(:|=)")
    total = 0
    for tier_dir in TIER_DIRS:
        for path in tier_dir.rglob("*.py"):
            if path.name == "__init__.py":
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if pattern.search(line):
                    total += 1
                    break
    return total


def main() -> int:
    """Backfill ADAPTER_NAME across every tier adapter module and return an exit code.

    Returns 1 unless exactly 108 ADAPTER_NAME declarations exist across
    tier0/tier1/tier2 after the backfill.
    """
    class_to_slug = read_registry_map()
    print(f"Loaded {len(class_to_slug)} concrete adapter slugs from ADAPTER_REGISTRY", file=sys.stderr)

    changed = 0
    skipped = 0
    for tier_dir in TIER_DIRS:
        for path in sorted(tier_dir.rglob("*.py")):
            if path.name == "__init__.py":
                continue
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            cls = find_adapter_class(tree)
            if cls is None:
                print(
                    f"WARNING: {path.relative_to(BACKEND_ROOT)} has no RetailerCrawlerAdapter subclass",
                    file=sys.stderr,
                )
                continue
            slug = class_to_slug.get(cls.name)
            if slug is None:
                print(f"ERROR: unknown class {cls.name} in {path.relative_to(BACKEND_ROOT)}", file=sys.stderr)
                return 1
            ok, msg = insert_adapter_name(path, slug)
            print(msg)
            if ok:
                changed += 1
            else:
                skipped += 1

    total = count_adapter_name_declarations()
    print(f"\nChanged: {changed} file(s); Skipped: {skipped} file(s); Total declarations: {total}", file=sys.stderr)
    if total != EXPECTED_ADAPTER_DECLARATIONS:
        print(
            f"ERROR: expected 108 ADAPTER_NAME declarations across tier0/1/2 after backfill; got {total}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
