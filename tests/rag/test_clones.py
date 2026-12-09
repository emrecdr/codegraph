"""Duplicates and similar code across a workspace: the same code (exact), the same code under other names and
literals (renamed), the same shape for most of its pieces (near), each a ranked lead with its score, never a link;
and definitions like one asked about, by their words and the imports they use."""

from __future__ import annotations

import ast
import asyncio
import gc
import json
import os
import subprocess
import sys
import weakref
from pathlib import Path

import pytest
from rag_helpers import repo, write

from codegraph_rag import Workspace, clones, duplicate_groups, duplicates, similar
from codegraph_rag.cache import folder_of
from codegraph_rag.cli import DONE, main

#: A module two repositories hold, one as a copy: a reformatted copy, its docstrings, comments and decorators
#: changed, is the same code.
LOGIN = '''"""Sign in once, and keep the token."""

from pathlib import Path


def keep_private(token: Path) -> None:
    """The token readable by its owner alone."""
    for path in (token, token.parent / "key.json"):
        if path.is_file():
            path.chmod(0o600)
    token.parent.chmod(0o700)


def unreachable(reason: Exception) -> int:
    print(f"could not reach the server: {reason}")
    if "CERTIFICATE" in str(reason):
        print("point SSL_CERT_FILE at the proxy's certificate")
    return 1


class Session:
    """A signed-in session."""

    def __init__(self, token: str) -> None:
        self.token = token
        self.tries = 0

    def header(self) -> dict[str, str]:
        self.tries += 1
        return {"Authorization": f"Bearer {self.token}"}


def tiny() -> int:
    return 1
'''

COPIED = '''"""The login, as another repository copied it."""
from pathlib import Path


@staticmethod  # a decorator is wiring, not code
def keep_private(token: Path) -> None:
    # A comment and a docstring of its own change nothing.
    for path in (token, token.parent / 'key.json'):
        if path.is_file():
            path.chmod(0o600)
    token.parent.chmod(
        0o700
    )


def unreachable(reason: Exception) -> int:
    """Says why."""
    print(f"could not reach the server: {reason}")
    if "CERTIFICATE" in str(reason):
        print("point SSL_CERT_FILE at the proxy's certificate")
    return 1


class Session:
    def __init__(self, token: str) -> None:
        self.token = token
        self.tries = 0

    def header(self) -> dict[str, str]:
        self.tries += 1
        return {"Authorization": f"Bearer {self.token}"}


def tiny() -> int:
    return 1
'''

#: The same code under other names and literals; a pair of two statements alone, below the renamed floor; a report
#: and its near copy, one statement more.
CALC = """
def total(lines):
    amount = 0
    for line in lines:
        amount += line.price * line.count
    return amount


def sum_up(rows):
    acc = 7
    for row in rows:
        acc += row.cost * row.qty
    return acc


def bump(x):
    y = x + 1
    return y


def shift(z):
    w = z + 2
    return w


def report(rows, out):
    seen = set()
    total = 0
    for row in rows:
        if row.name in seen:
            continue
        seen.add(row.name)
        total += row.size
        out.write(f"{row.name}: {row.size}\\n")
    out.write(f"total: {total}\\n")
    return total
"""

REPORT_AGAIN = """
def report_again(rows, out):
    seen = set()
    total = 0
    for row in rows:
        if row.name in seen:
            continue
        seen.add(row.name)
        total += row.size
        out.write(f"{row.name}: {row.size}\\n")
    out.write(f"total: {total}\\n")
    out.flush()
    return total


def bump_again(x):
    y = x + 1
    return y
"""


def workspace(tmp_path: Path, **kwargs: bool) -> Workspace:
    """`app` holds the login, a calculator and a test that copies a function; `tool` copies the login."""
    repo(
        tmp_path,
        "app",
        {
            "pkg/__init__.py": "",
            "pkg/login.py": LOGIN,
            "pkg/calc.py": CALC,
            "pkg/more.py": REPORT_AGAIN,
            "tests/test_login.py": LOGIN.split("\n\nclass Session")[0] + "\n",
        },
    )
    repo(
        tmp_path,
        "tool",
        {"tool/__init__.py": "", "tool/interfaces/__init__.py": "", "tool/interfaces/login.py": COPIED},
    )
    return Workspace.open(tmp_path, **kwargs)


def test_a_copied_file_is_found_definition_by_definition_and_rolled_up(tmp_path: Path) -> None:
    found = duplicates(workspace(tmp_path), "app/pkg/login.py")
    copy = "tool/tool/interfaces/login.py"
    # tiny, one statement, is too small to compare; Session, its two methods, keep_private and unreachable are not
    assert (found.asked, found.compared) == ("app/pkg/login.py", 5)
    assert [(one.place, one.matched, one.of) for one in found.shares] == [(copy, 5, 5)]
    # a class's methods are folded into it where the two classes are copies
    assert [(one.definition, one.other, one.how, one.score) for one in found.clones] == [
        ("app/pkg/login.py::Session", f"{copy}::Session", "exact", 1.0),
        ("app/pkg/login.py::keep_private", f"{copy}::keep_private", "exact", 1.0),
        ("app/pkg/login.py::unreachable", f"{copy}::unreachable", "exact", 1.0),
    ]


def test_a_test_that_copies_code_is_found_only_when_tests_are_asked_for(tmp_path: Path) -> None:
    held = workspace(tmp_path)
    test = "app/tests/test_login.py::keep_private"
    assert test not in {one.other for one in duplicates(held, "app/pkg/login.py::keep_private").clones}
    asked = duplicates(held, "app/pkg/login.py::keep_private", tests=True)
    assert test in {one.other for one in asked.clones}
    assert asked.shares == ()  # a definition is rolled up into nothing


def test_the_same_code_under_other_names_and_literals_is_renamed_above_its_floor(tmp_path: Path) -> None:
    held = workspace(tmp_path)
    assert [(one.other, one.how) for one in duplicates(held, "app/pkg/calc.py::total").clones] == [
        ("app/pkg/calc.py::sum_up", "renamed")
    ]
    # two statements: an exact copy is found, a renamed one is below the floor of three
    assert [(one.other, one.how) for one in duplicates(held, "app/pkg/calc.py::bump").clones] == [
        ("app/pkg/more.py::bump_again", "exact")
    ]


def test_a_near_copy_is_a_lead_with_its_score(tmp_path: Path) -> None:
    found = duplicates(workspace(tmp_path), "app/pkg/calc.py::report").clones
    assert [(one.other, one.how) for one in found] == [("app/pkg/more.py::report_again", "near")]
    assert clones.NEAR <= found[0].score < 1


def test_a_folder_is_rolled_up_per_other_folder(tmp_path: Path) -> None:
    found = duplicates(workspace(tmp_path), "app/pkg")
    # login's five, calc's five and more's two; inside the folder, its own copies are listed
    assert (found.asked, found.compared) == ("app/pkg", 12)
    assert [(one.place, one.matched, one.of) for one in found.shares] == [("tool/tool/interfaces", 5, 12)]
    pairs = [(one.definition, one.other, one.how) for one in found.clones]
    assert ("app/pkg/calc.py::report", "app/pkg/more.py::report_again", "near") in pairs
    assert ("app/pkg/more.py::report_again", "app/pkg/calc.py::report", "near") not in pairs  # said once


def test_a_target_not_in_the_workspace_is_refused_naming_what_it_may_be(tmp_path: Path) -> None:
    held = workspace(tmp_path)
    with pytest.raises(ValueError, match=r"did you mean: app/pkg/login\.py"):
        duplicates(held, "login.py")
    with pytest.raises(ValueError, match="no function or class"):
        duplicates(held, "app/pkg/nothing.py::keep_private")
    with pytest.raises(ValueError, match="no function or class"):
        similar(held, "app/pkg/login.py")


def test_groups_are_every_copy_once_a_class_s_methods_folded_into_it(tmp_path: Path) -> None:
    found = duplicate_groups(workspace(tmp_path))
    groups = {(one.how, one.members) for one in found.groups}
    copy = "tool/tool/interfaces/login.py"
    assert ("exact", ("app/pkg/login.py::Session", f"{copy}::Session")) in groups
    assert ("exact", ("app/pkg/login.py::keep_private", f"{copy}::keep_private")) in groups
    assert ("renamed", ("app/pkg/calc.py::sum_up", "app/pkg/calc.py::total")) in groups
    assert not any(".header" in member or ".__init__" in member for _, members in groups for member in members)
    assert not any("tests/" in member for _, members in groups for member in members)  # tests only when asked
    with_tests = duplicate_groups(workspace(tmp_path / "again"), tests=True).groups
    assert any("app/tests/test_login.py::keep_private" in one.members for one in with_tests)


def test_similar_definitions_are_ranked_leads_by_words_and_imports_with_scores(tmp_path: Path) -> None:
    store = (
        "import json\nfrom pathlib import Path\nfrom records import Record, check\n\n\n"
        "def read_records(path):\n"
        '    """Read the records kept at a path."""\n'
        "    data = json.loads(Path(path).read_text())\n"
        "    return [check(Record(**one)) for one in data]\n\n\n"
        "def helper():\n    return 1\n"
    )
    writer = (
        "import json\nfrom pathlib import Path\nfrom records import Record, check\n\n\n"
        "def write_records(path, records):\n"
        '    """Write the records to a path."""\n'
        "    Path(path).write_text(json.dumps([vars(check(one)) for one in records if isinstance(one, Record)]))\n"
    )
    other = "def colour_of_the_sky():\n    return 'blue'\n"
    repo(
        tmp_path,
        "r",
        {
            "records.py": "class Record: pass\ndef check(x): return x\n",
            "store.py": store,
            "writer.py": writer,
            "o.py": other,
        },
    )
    leads = similar(Workspace.open(tmp_path), "r/store.py::read_records")
    assert leads[0].definition == "r/writer.py::write_records" and leads[0].rank == 1
    assert leads[0].score > 0 and leads[0].words > 0 and leads[0].imports > 0
    assert not any(one.definition.startswith("r/store.py::") for one in leads)  # its own file is no lead
    assert [one.rank for one in leads] == list(range(1, len(leads) + 1))


def test_fingerprints_are_cached_by_commit_and_hold_no_source_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = (
        "def connect(open_with):\n"
        "    password = 'hunter2-not-for-anyone'\n"
        "    handle = open_with(password)\n"
        "    return handle\n"
    )
    repo(tmp_path, "r", {"a.py": secret, "b.py": secret.replace("hunter2-not-for-anyone", "another")})
    found = duplicates(Workspace.open(tmp_path), "r/a.py::connect").clones
    assert [(one.other, one.how) for one in found] == [("r/b.py::connect", "renamed")]  # literals differ
    kept = (folder_of(tmp_path) / "rag.r.clones.json").read_text()
    assert "hunter2" not in kept and "password" not in kept and "connect" in kept  # names and hashes alone
    monkeypatch.setattr(clones, "prints_of_repo", lambda *_: pytest.fail("built again"))
    assert duplicates(Workspace.open(tmp_path), "r/a.py::connect").clones == found


def test_a_cache_of_another_shape_is_built_again_and_none_is_written_without_the_cache(tmp_path: Path) -> None:
    repo(tmp_path, "r", {"a.py": CALC})
    duplicates(Workspace.open(tmp_path), "r/a.py")
    cached = folder_of(tmp_path) / "rag.r.clones.json"
    held = json.loads(cached.read_text())
    held["value"]["definitions"] = {"a.py::total": ["x", 3]}
    cached.write_text(json.dumps(held))
    assert duplicates(Workspace.open(tmp_path), "r/a.py::total").clones != ()
    cached.unlink()
    duplicates(Workspace.open(tmp_path, use_cache=False), "r/a.py::total")
    assert not cached.exists()


def test_one_edited_file_is_fingerprinted_again_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The simplify pass over 0.4.0: fingerprints were kept by the repository's label, so one edit fingerprinted the
    whole repository again (0.95 s in adk_review). They are kept by each file's text, as the records are."""
    first = workspace(tmp_path)
    found = duplicates(first, "app/pkg/calc.py")
    write(tmp_path / "app", {"pkg/more.py": REPORT_AGAIN + "\n\ndef added(x):\n    y = x * 3\n    return y\n"})
    made: list[list[str]] = []
    whole = clones.prints_of_repo

    def counted(texts: dict[str, str], graph: object) -> dict[str, clones.Print]:
        made.append(sorted(texts))
        return whole(texts, graph)  # type: ignore[arg-type]

    monkeypatch.setattr(clones, "prints_of_repo", counted)
    again = Workspace.open(tmp_path, previous=first)
    assert duplicates(again, "app/pkg/calc.py") == found
    assert made == [["pkg/more.py"]]


def test_a_replaced_workspace_s_fingerprints_are_freed_at_once(tmp_path: Path) -> None:
    """The simplify pass over 0.4.0: `Clones` held its workspace, a cycle through `Workspace.clones`, so a replaced
    workspace's near pieces (129-155 MB on the owner's workspace) lived until the cycle collector ran."""
    first = workspace(tmp_path)
    duplicates(first, "app/pkg/calc.py")  # its fingerprints and near pieces made
    held = weakref.ref(first.clones)
    gc.disable()
    try:
        write(tmp_path / "app", {"pkg/calc.py": CALC + "\n"})
        assert Workspace.open(tmp_path, previous=first) is not first
        del first
        assert held() is None
    finally:
        gc.enable()


def test_answers_are_the_same_whatever_the_hash_seed(tmp_path: Path) -> None:
    workspace(tmp_path)

    def answered(seed: str) -> str:
        env = {**os.environ, "PYTHONHASHSEED": seed}
        done = subprocess.run(
            [sys.executable, "-m", "codegraph_rag", "-C", str(tmp_path), "--no-cache", "--json", "duplicates", "app"],
            capture_output=True,
            env=env,
            check=True,
        )
        return done.stdout.decode()

    assert answered("0") == answered("1") == answered("2")


def test_the_command_line_answers_each_question(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    workspace(tmp_path)
    code = main(["-C", str(tmp_path), "duplicates", "app/pkg/login.py"])
    out = capsys.readouterr().out
    assert code == DONE and "5 of 5 definitions are in tool/tool/interfaces/login.py" in out
    assert "app/pkg/login.py::keep_private ~ tool/tool/interfaces/login.py::keep_private: exact" in out
    main(["-C", str(tmp_path), "duplicates", "app/pkg/calc.py::report"])
    assert "near, 0." in capsys.readouterr().out
    main(["-C", str(tmp_path), "duplicate-groups", "--tests"])
    assert "app/tests/test_login.py::keep_private" in capsys.readouterr().out
    main(["-C", str(tmp_path), "--json", "similar", "app/pkg/login.py::keep_private", "--limit", "2"])
    leads = json.loads(capsys.readouterr().out)
    assert len(leads) <= 2 and leads[0]["definition"] == "tool/tool/interfaces/login.py::keep_private"
    assert {"rank", "score", "words", "imports"} <= set(leads[0])


def test_the_mcp_server_has_a_tool_for_each_question(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    from codegraph_rag.mcp_server import build_server

    workspace(tmp_path)
    server = build_server(tmp_path)

    async def asked() -> tuple[set[str], str, str, str]:
        names = {tool.name for tool in await server.list_tools()}
        found = await server.call_tool("duplicates", {"target": "app/pkg/login.py"})
        groups = await server.call_tool("duplicate_groups", {})
        leads = await server.call_tool("similar_code", {"definition": "app/pkg/login.py::keep_private"})
        return names, *(_text(one) for one in (found, groups, leads))

    names, found, groups, leads = asyncio.run(asked())
    assert {"duplicates", "duplicate_groups", "similar_code"} <= names
    assert "5 of 5 definitions are in tool/tool/interfaces/login.py" in found
    assert "app/pkg/login.py::keep_private" in groups
    assert leads.startswith("Leads like app/pkg/login.py::keep_private")
    assert "1. tool/tool/interfaces/login.py::keep_private (score " in leads


def _text(result: object) -> str:
    return "\n".join(getattr(block, "text", "") for block in getattr(result, "content", ()))


def test_code_that_differs_where_a_list_holds_no_node_is_no_copy(tmp_path: Path) -> None:
    """`{**a, **b}` holds no key, `{a: b}` one: read as their nodes alone, both were a dictionary of a and b."""
    code = (
        "def merged(a, b):\n    held = {**a, **b}\n    return held\n\n\n"
        "def keyed(a, b):\n    held = {a: b}\n    return held\n\n\n"
        "def late(*, a, b=1):\n    held = (a, b)\n    return held\n\n\n"
        "def early(*, a=1, b):\n    held = (a, b)\n    return held\n"
    )
    repo(tmp_path, "r", {"m.py": code})
    held = Workspace.open(tmp_path)
    assert duplicates(held, "r/m.py::merged").clones == ()
    assert duplicates(held, "r/m.py::late").clones == ()


def test_an_integer_literal_past_python_s_decimal_limit_is_hashed_and_compared(tmp_path: Path) -> None:
    """Review round 1 of 0.4.0, F8: `repr` of an integer of more than 4,300 decimal digits raises ValueError, though a
    hexadecimal literal that long parses, so every question of copies in the workspace failed. Two copies holding one
    are found, one holding another integer is no exact copy, and a small integer hashes as it did."""
    big = "0x" + "f" * 3_700
    body = "    x = {}\n    y = x + 1\n    return y\n\n\n"
    code = "".join(f"def {name}():\n{body.format(value)}" for name, value in [("f", big), ("g", big), ("h", big + "e")])
    repo(tmp_path, "r", {"m.py": code})
    held = Workspace.open(tmp_path)
    assert [(one.how, one.members) for one in duplicate_groups(held).groups] == [
        ("exact", ("r/m.py::f", "r/m.py::g")),
        ("renamed", ("r/m.py::f", "r/m.py::g", "r/m.py::h")),
    ]
    small = 2**2000 - 1  # 603 digits: as written, as before
    assert clones._labels(ast.Constant(small), [("value", small)], False, {}) == (
        f"Constant\x1e{small}",
        "Constant\x1eint",
    )
