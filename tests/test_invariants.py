"""What every graph holds, over trees made at random from a few names that collide on purpose: folders, modules and
classes of the same names, imports of each other, star imports, a class named as its base. Seeded, so each run makes
the same trees. The Graphify audit: such a test found a class read as its own parent, where every example passed."""

from __future__ import annotations

import ast
import hashlib
import inspect
import json
import os
import random
import subprocess
import sys
import types
from pathlib import Path

import pytest

from codegraph import BrokenImport, BrokenUse, Delta, Graph, build, diff, looks_like_test
from codegraph.config import declared
from codegraph.extract import extract, facts_of
from codegraph.link import link
from codegraph.model import module_parts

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
    on a declared type's object and on a constructed one; a class made inside a function, on one of the names, whose
    method calls another on its object (codegraph 0.5.0, item 5); and a fixture, autouse or not, a test requests by its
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
        f"def make_it():\n    class Made({other}):\n        def go(self):\n            return self.{name}()\n"
        f"    return Made().go()\n"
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


def _compiled_classes(text: str) -> set[str]:
    """Every class's qualified name as CPython's compiler gives it (`co_qualname` of each class body's code, one with no
    fast locals), made in a function too (`make_it.<locals>.Made`): what the graph names them by. A name first bound
    otherwise in another branch keeps that definition's kind (`B = None` in an `except`, then `class B`), as before."""
    found: set[str] = set()
    todo = [compile(text, "<tree>", "exec", dont_inherit=True)]
    while todo:
        for one in todo.pop().co_consts:
            if isinstance(one, types.CodeType):
                if not one.co_flags & inspect.CO_NEWLOCALS:
                    found.add(one.co_qualname)
                todo.append(one)
    return found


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
    parsed = {one.path for one in g.files if one.parsed}
    outside = {(one.path, one.line, one.module) for one in g.imports if one.status == "external" and not one.packages}
    off = [(one, tuple(one.module.split("."))) for one in g.off_path()]
    assert all((one.path, one.line, one.module) in outside for one, _parts in off), seed
    assert all(parts[0] not in sys.stdlib_module_names for _one, parts in off), seed
    assert all(set(one.files) <= parsed for one, _parts in off), seed
    assert all(module_parts(path)[-len(parts) :] == parts for one, parts in off for path in one.files), seed
    for path, text in files.items():  # every class CPython makes is a definition, and every class here one it makes
        named = {one.qualname: one.kind for one in g.symbols if one.path == path}
        compiled = _compiled_classes(text)
        assert compiled <= named.keys() and {name for name, kind in named.items() if kind == "class"} <= compiled, seed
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
    is ambiguous exactly where two files or more answer it; each local import makes an importer; each off-path lead is
    an import outside, through no package here and of no standard library name, and each file it lists is parsed and
    ends in the module's parts; the facts' order changes nothing, with pytest's `pythonpath` read for the files a
    session imports too; nor does a file of another language or at a path git never lists."""
    for seed in range(first, first + 25):
        _holds(tree(seed), seed)


# Guards RULE-001 in docs/project-records/HARD_RULES.md.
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


def renamed(seed: int) -> tuple[dict[str, str], dict[str, str]]:
    """A tree, and the same tree after a change: a name renamed in some of its files and kept in the others, as a
    rename that misses a caller does, two files deleted and two of another tree added; the same for the same seed.
    Over the 150, 15 uses and 25 imports broken, 74 calls possibly broken; no tree holds an ambiguous record, so the
    golden cases and test_delta.py hold that list."""
    files = tree(seed)
    pick = random.Random(seed + 2_000_000)
    old, new = pick.choice(NAMES), pick.choice(("Q", "R", "core2"))
    head = {path: text.replace(old, new) if pick.random() < 0.5 else text for path, text in files.items()}
    for _ in range(2):
        if len(head) > 1:
            head.pop(pick.choice(sorted(head)))
    other = tree(seed + SEEDS)
    head.update(pick.sample(sorted(other.items()), min(2, len(other))))
    return files, head


def dropped(seed: int) -> tuple[dict[str, str], dict[str, str]]:
    """A tree, and the same tree with one import at a module's top taken out: a module that stops passing a name on
    (codegraph 0.5.10), which `renamed` seldom makes alone."""
    files = tree(seed)
    pick = random.Random(seed + 3_000_000)
    held = [
        (path, at)
        for path, text in sorted(files.items())
        for at, line in enumerate(text.splitlines())
        if line.startswith(("from ", "import ")) and line != "import pytest"
    ]
    if not held:
        return files, files
    path, at = pick.choice(held)
    lines = files[path].splitlines()
    return files, {**files, path: "\n".join((*lines[:at], *lines[at + 1 :], ""))}


#: One name bound to two modules by two functions' own imports, both dropping what each function patches: which one a
#: use asks was read from a set.
TWICE = "from unittest import mock\n" + "".join(
    f"def f{one}():\n    import {one} as m\n    mock.patch.object(m, 'old').start()\n" for one in ("ash", "elm")
)


def _lost(one: BrokenUse | BrokenImport, base: Graph, head: Graph) -> bool:
    """Whether `lost` is what the base's record reached, or else a name a module of the base passed on, no definition of
    it, and binds no more at the head: for a use, one its own name holds."""
    if one.lost == (one.base.symbol or one.base.target):
        return True
    module, _, name = one.lost.partition("::")
    passed = {(module, name), (module, "*")} & set(base._bound_at_top) and one.lost not in base._kinds
    asked = isinstance(one, BrokenImport) or name in one.head.name.split(".")[1:]
    return bool(passed) and asked and head._binds_not(module, name)


def _diff_holds(base: Graph, head: Graph, seed: int) -> None:
    """What every delta holds: nothing against itself; removed and added by id; each broken record matched by its key
    (a read past which its code called, by the call written the same), with what it lost (`_lost`),
    reaching nothing gone at the head in its place; the ambiguous an ambiguous record's; the possibly broken unresolved
    calls none of the broken holds; each list sorted."""
    assert diff(base, base) == Delta(), seed
    delta = diff(base, head)
    ids, files = {one.id for one in head.symbols}, {one.path for one in head.files}
    assert not {one.id for one in delta.removed} & ids and not {one.id for one in delta.added} & set(base._kinds), seed
    for one in delta.broken_uses:
        assert (one.base.path, one.base.user, one.base.name) == (one.head.path, one.head.user, one.head.name), seed
        kinds = (one.base.kind, one.head.kind)
        assert kinds[0] == kinds[1] or kinds in (("read", "call"), ("read", "decorator")), seed
    for one in (*delta.broken_uses, *delta.broken_imports):
        assert one.base.status == "local" and _lost(one, base, head), seed
        assert one.lost not in ids | files and one.head.status != "ambiguous" and not one.head.symbol, seed
    assert all("ambiguous" in (one.base.status, one.head.status) for one in delta.ambiguous), seed
    told = {one.head for one in delta.broken_uses}
    assert all(one.status == "unresolved" and one not in told for one in delta.possibly_broken), seed
    for name in ("removed", "added", "broken_uses", "broken_imports", "possibly_broken"):
        assert list(getattr(delta, name)) == sorted(getattr(delta, name)), (seed, name)


@pytest.mark.parametrize("first", range(0, SEEDS, 50))
def test_a_change_made_at_random_gives_a_delta_that_holds_what_every_delta_holds(first: int) -> None:
    """The graph diff (amb #1179-#1181) over trees whose names collide on purpose, each changed by a rename that misses
    some files, and by an import taken out."""
    for seed in range(first, first + 50):
        for base, head in (renamed(seed), dropped(seed)):
            _diff_holds(build(base, commit="a"), build(head, commit="b"), seed)


def test_the_same_change_gives_the_same_delta_under_every_hash_seed() -> None:
    """`diff` keeps sets of records and ids: none of their order may reach its answer (the Graphify audit's rule for
    graphs, held for the delta too)."""
    golden = json.loads((Path(__file__).parent / "golden" / "resolution.json").read_text(encoding="utf-8"))
    pairs = [
        (
            case["files"],
            {path: text for path, text in {**case["files"], **case["head"]}.items() if text is not None},
            case.get("moved"),
        )
        for case in golden["cases"]
        if "head" in case
    ]
    pairs += [(*change(seed), None) for seed in range(30) for change in (renamed, dropped)]
    passes = {"utils.py": "def old(): pass\n", "use.py": TWICE}
    before, after = ({**passes, "ash.py": one, "elm.py": one} for one in ("from utils import old\n", ""))
    pairs.append((before, after, None))
    code = (
        "import hashlib, json, sys\nfrom codegraph import build, diff\n"
        "pairs = json.load(sys.stdin)\n"
        "text = ''.join(repr(diff(build(a, commit='a'), build(b, commit='b'), m)) for a, b, m in pairs)\n"
        "print(hashlib.sha256(text.encode()).hexdigest())"
    )
    said = {
        subprocess.run(
            [sys.executable, "-c", code],
            input=json.dumps(pairs),
            env=os.environ | {"PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        for seed in ("0", "1", "2")
    }
    here = "".join(repr(diff(build(a, commit="a"), build(b, commit="b"), moved)) for a, b, moved in pairs)
    assert said == {f"{hashlib.sha256(here.encode()).hexdigest()}\n"}
