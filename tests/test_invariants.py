"""What every graph holds, over trees made at random from a few names that collide on purpose: folders, modules and
classes of the same names, imports of each other, star imports, a class named as its base. Seeded, so each run makes
the same trees. The Graphify audit: such a test found a class read as its own parent, where every example passed."""

from __future__ import annotations

import ast
import hashlib
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

from codegraph import Graph, build, looks_like_test
from codegraph.config import declared
from codegraph.extract import extract, facts_of
from codegraph.link import link

FOLDERS = ("", "pkg/", "pkg/sub/", "app/", "src/pkg/", "tests/", "lib/")
MODULES = ("core", "util", "base", "types", "test_core", "__init__")
NAMES = ("A", "B", "Base", "core", "util")
DOTTED = ("core", "util", "pkg", "pkg.core", "pkg.sub", "pkg.sub.util", "app.base", "lib.core", "types", "base")
SEEDS = 150
#: pytest's path for the tests, and so for every file a session of them imports (`_Index.settle`).
SESSION = {"pytest.ini": "[pytest]\npythonpath = lib src app\n"}


def tree(seed: int) -> dict[str, str]:
    """A small tree of Python files, the same for the same seed."""
    pick = random.Random(seed)
    files = {}
    for _ in range(pick.randint(2, 8)):
        lines = [_statement(pick) for _ in range(pick.randint(1, 5))]
        files[f"{pick.choice(FOLDERS)}{pick.choice(MODULES)}.py"] = "\n".join(lines) + "\n"
    uses = random.Random(seed + 1_000_000)  # its own, so each tree's imports and classes stay as they were made
    return {path: text + _using(uses) for path, text in files.items()}


def _using(pick: random.Random) -> str:
    """A function and a class whose code uses the names: called, through a module, on the object, through `super`,
    on a declared type's object and on a constructed one; and a fixture, autouse or not, a test requests by its
    parameters and by `usefixtures`."""
    name, other, module = pick.choice(NAMES), pick.choice(NAMES), pick.choice(DOTTED)
    calls = [
        f"{name}()",
        f"{module}.{other}()",
        f"x.{other}()",
        f"{name}().{other}()",
        f"y = {other}()\n    y.{name}()",
        f"getattr({module}, {other!r})",
        f"importlib.import_module({module!r})",
    ]
    body = "\n    ".join(pick.sample(calls, 3))
    method = pick.choice((f"self.{other}()", f"super().{other}()", f"cls.{name}()"))
    return (
        f"def use_it(x: {pick.choice(NAMES)}):\n    {body}\n"
        f"class Using({name}):\n    def go(self, cls):\n        {method}\n"
        f"import pytest\n@pytest.fixture(autouse={pick.choice((True, False))})\ndef fx_{name}({other}):\n    {name}()\n"
        f"@pytest.mark.usefixtures({other!r})\ndef test_{name}(fx_{name}, {name}, tmp_path):\n    pass\n"
    )


def _statement(pick: random.Random) -> str:
    name, other, module = pick.choice(NAMES), pick.choice(NAMES), pick.choice(DOTTED)
    return pick.choice(
        (
            f"from {module} import {name}",
            f"import {module}",
            f"from .{pick.choice(MODULES[:4])} import {name}",
            f"from . import {pick.choice(MODULES[:4])}",
            f"from .{pick.choice(MODULES[:4])} import *",
            f"class {name}({name}):\n    pass",
            f"class {name}({other}):\n    pass",
            f"class {name}({module}.{other}):\n    pass",
            f"def {name}():\n    pass",
            f"{name} = 1",
            f"__all__ = [{name!r}]",
            f"try:\n    from {module} import {name}\nexcept ImportError:\n    {name} = None",
        )
    )


def _holds(files: dict[str, str], seed: int) -> None:
    g = build(files, commit="c")
    assert Graph.from_json(g.to_json()) == g, seed
    ids = {one.id for one in g.symbols}
    assert {one.symbol for one in g.imports if one.symbol} <= ids, seed
    assert {one.target for one in g.inherits if one.target} <= ids, seed
    assert all(one.target != one.symbol for one in g.inherits), seed
    classes = [one.id for one in g.symbols if one.kind == "class"]
    assert all(set(g.lookup(cls, name)) <= ids for cls in classes for name in NAMES), seed
    kinds = {one.id: one.kind for one in g.symbols}
    assert all(kinds.get(base) != "class" for cls in classes for base in g.open_bases(cls)), seed
    assert all(set(g.importers(one.path, tests=True)) <= set(g.users(one.path, tests=True)) for one in g.files), seed
    assert all((one.status == "ambiguous") == (len(one.candidates) >= 2) for one in g.imports), seed
    assert all(one.path in g.importers(one.target, tests=True) for one in g.imports if one.local), seed
    assert all(not one.user or f"{one.path}::{one.user}" in ids for one in g.uses), seed
    assert {one.symbol for one in g.uses if one.symbol} <= ids, seed
    assert all(set(g.overrides(one.symbol)) <= ids for one in g.uses if one.dispatch), seed
    assert all(one in g.callees(one.user_id) for one in g.uses if one.kind == "call"), seed
    assert all(one in g.callers(one.symbol, tests=True) for one in g.uses if one.kind == "call" and one.symbol), seed
    leads = [(one, symbol.qualname) for symbol in g.symbols for one in g.possible_callers(symbol.id, tests=True)]
    named = all(one.name.endswith(qualname.rpartition(".")[2]) for one, qualname in leads)
    assert named and all(one.status == "unresolved" for one, _qualname in leads), seed
    facts = [extract(path, text) for path, text in files.items()]
    assert [facts_of(path, text, ast.parse(text)) for path, text in files.items()] == facts, seed
    held = dict(zip(files, facts, strict=True))
    assert build(files, commit="c", extracted=held).to_json() == g.to_json(), seed
    random.Random(seed).shuffle(facts)
    assert link(facts, commit="c", tests=looks_like_test).to_json() == g.to_json(), seed
    session = build(files, commit="c", config=SESSION)
    assert Graph.from_json(session.to_json()) == session, seed
    roots = declared(SESSION, files)
    assert link(facts, commit="c", tests=looks_like_test, roots=roots).to_json() == session.to_json(), seed
    beside = build({**files, "notes.md": "# x\n", "/abs/core.py": "A = 1\n", "a/../util.py": "B = 1\n"}, commit="c")
    assert (beside.symbols, beside.imports, beside.inherits, beside.covers, beside.uses) == (
        g.symbols,
        g.imports,
        g.inherits,
        g.covers,
        g.uses,
    ), seed


@pytest.mark.parametrize("first", range(0, SEEDS, 25))
def test_a_tree_made_at_random_holds_what_every_graph_holds(first: int) -> None:
    """It reads back whole; each id an import or a base names is a definition's; no class is its own base; an import
    is ambiguous exactly where two files or more answer it; each local import makes an importer; the facts' order
    changes nothing, with pytest's `pythonpath` read for the files a session imports too; nor does a file of another
    language or at a path git never lists."""
    for seed in range(first, first + 25):
        _holds(tree(seed), seed)


def test_the_same_trees_give_the_same_bytes_under_every_hash_seed() -> None:
    """A set's order changes with each process's hash seed, so a graph that let one through would differ from run to
    run while every test in one process passed (the Graphify audit)."""
    golden = json.loads((Path(__file__).parent / "golden" / "resolution.json").read_text(encoding="utf-8"))
    trees = [(case["files"], case.get("config")) for case in golden["cases"]]
    trees += [(tree(seed), SESSION if seed % 2 else None) for seed in range(30)]
    code = (
        "import hashlib, json, sys\nfrom codegraph import build\n"
        "text = ''.join(build(f, commit='c', config=c).to_json() for f, c in json.load(sys.stdin))\n"
        "print(hashlib.sha256(text.encode()).hexdigest())"
    )
    said = {
        subprocess.run(
            [sys.executable, "-c", code],
            input=json.dumps(trees),
            env=os.environ | {"PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("0", "1", "2")
    }
    built = "".join(build(files, commit="c", config=config).to_json() for files, config in trees)
    here = hashlib.sha256(built.encode()).hexdigest()
    assert said == {f"{here}\n"}
