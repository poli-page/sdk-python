#!/usr/bin/env python3
"""Lists the public symbols of the `poli_page` package, one per line.

Usage: scripts/public_symbols.py <repository> [<git revision>]

Lists those of the checkout, or of a revision of it. `check-contract-version.sh` runs it on
the last release and on the checkout, and compares the two lists. It reads the sources
without importing them, with the standard library only: the Publish workflow runs it before
it installs anything.

A symbol is a name of a public module (`poli_page.x`, `poli_page.fs.x`; `__all__` where a
module has one), a parameter of its functions (`…(name)`), or a member of a public class,
wherever that class is defined: `Class.member`, `Class.method(name)`, and `Class(name)` for
its constructor. Members inherited from a class of the package count, and so do the methods
behind `with` and `async with`.
"""

from __future__ import annotations

import ast
import io
import subprocess
import sys
import tarfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

Function = ast.FunctionDef | ast.AsyncFunctionDef
PACKAGE = "src/poli_page"
# Public despite their underscores: what `with` and `async with` call. Callers never pass
# their parameters, so only their names are symbols.
CONTEXT_MANAGER = {"__enter__", "__exit__", "__aenter__", "__aexit__"}


def is_public(name: str) -> bool:
    return not name.startswith("_")


def targets(node: ast.AST) -> list[ast.expr]:
    """What an assignment binds; nothing for any other node."""
    if isinstance(node, ast.Assign):
        return node.targets
    return [node.target] if isinstance(node, ast.AnnAssign) else []


def parameters(function: Function) -> list[str]:
    args = function.args
    every = [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
    return [arg.arg for arg in every if arg and arg.arg not in ("self", "cls")]


def members(name: str, classes: dict[str, ast.ClassDef]) -> dict[str, list[str]]:
    """Each public member of a class, as the suffixes its symbols add to a class name."""
    found: dict[str, list[str]] = {}
    for base in classes[name].bases:
        if isinstance(base, ast.Name) and base.id in classes:
            found.update(members(base.id, classes))
    for node in classes[name].body:
        if isinstance(node, Function) and node.name == "__init__":
            found["__init__"] = [f"({each})" for each in parameters(node)]
            for target in (t for child in ast.walk(node) for t in targets(child)):
                owner, _, attribute = ast.unparse(target).partition(".")
                if owner == "self" and attribute.isidentifier() and is_public(attribute):
                    found[attribute] = [f".{attribute}"]
        elif isinstance(node, Function):
            if node.name in CONTEXT_MANAGER:
                found[node.name] = [f".{node.name}"]
            elif is_public(node.name):
                method = f".{node.name}"
                found[node.name] = [method, *(f"{method}({each})" for each in parameters(node))]
        else:
            for target in targets(node):
                if isinstance(target, ast.Name) and is_public(target.id):
                    found[target.id] = [f".{target.id}"]
    return found


def exported(module: ast.Module) -> Iterator[str]:
    """The public names of a module: its `__all__`, else what it defines itself."""
    defined: list[str] = []
    for node in module.body:
        if isinstance(node, Function):
            defined += [node.name, *(f"{node.name}({each})" for each in parameters(node))]
        elif isinstance(node, ast.ClassDef):
            defined.append(node.name)
        for target in targets(node):
            if not isinstance(target, ast.Name):
                continue
            if target.id == "__all__" and isinstance(node, ast.Assign):
                yield from ast.literal_eval(node.value)
                return
            defined.append(target.id)
    yield from filter(is_public, defined)


def sources(root: Path, revision: str | None) -> Iterator[tuple[PurePosixPath, bytes]]:
    """Each module of the package, by its path inside it."""
    if revision is None:
        for path in (root / PACKAGE).rglob("*.py"):
            yield PurePosixPath(path.relative_to(root / PACKAGE).as_posix()), path.read_bytes()
        return
    command = ["git", "-C", str(root), "archive", revision, PACKAGE]
    archive = subprocess.run(command, check=True, capture_output=True).stdout
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        for member in tar:
            file = tar.extractfile(member) if member.name.endswith(".py") else None
            if file:
                yield PurePosixPath(member.name).relative_to(PACKAGE), file.read()


def public_symbols(root: Path, revision: str | None = None) -> set[str]:
    symbols: set[str] = set()
    classes: dict[str, ast.ClassDef] = {}
    for path, source in sources(root, revision):
        module = ast.parse(source, filename=str(path))
        classes.update({n.name: n for n in module.body if isinstance(n, ast.ClassDef)})
        parts = [p for p in path.with_suffix("").parts if p != "__init__"]
        if all(map(is_public, parts)):
            prefix = ".".join(["poli_page", *parts])
            symbols.update(f"{prefix}.{name}" for name in exported(module))
    for name in filter(is_public, classes):
        for suffixes in members(name, classes).values():
            symbols.update(f"{name}{suffix}" for suffix in suffixes)
    return symbols


if __name__ == "__main__":
    print("\n".join(sorted(public_symbols(Path(sys.argv[1]), *sys.argv[2:]))))
