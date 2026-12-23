"""`bump`: what the next bump of a consumer's git pin on a workspace repository breaks in the consumer's code, read by
codegraph's own `diff` between the consumer's graph with the dependency at the pinned commit (from git's objects) and
with it as the workspace reads it now; a pin it cannot check said so, never guessed."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from rag_helpers import SHARED, commit, editable, git, partial_clone, repo, text_of, tripwire, write

import codegraph_rag.link
from codegraph import FileFacts
from codegraph_rag import Break, Workspace, bump, discover, render
from codegraph_rag.cli import DONE, USAGE, main
from codegraph_rag.model import Finding
from codegraph_rag.query import CHECKED, SAME, UNCHECKED

#: A packaged library, `shared-lib`, its code under src/shared.
LIB = {
    "pyproject.toml": SHARED["pyproject.toml"],
    "src/shared/__init__.py": "",
    "src/shared/api.py": "def charge(amount):\n    return amount\n",
    "tests/test_api.py": "from shared.api import charge\n",
}
#: The consumer's code that calls the library.
PAY = "from shared.api import charge\n\n\ndef pay():\n    return charge(1)\n"


def pinned_at(tmp_path: Path, rev: str = "", files: dict[str, str] = LIB) -> tuple[Path, str]:
    """A workspace of `shared` (`files`) and a `service` that pins it by git at `rev` (shared's first commit where
    none is given): the library's folder, and the commit pinned."""
    shared = repo(tmp_path, "shared", files)
    rev = rev or git(shared, "rev-parse", "HEAD")
    requirement = f"shared-lib @ git+https://example.invalid/shared@{rev}"
    repo(
        tmp_path,
        "service",
        {
            "pyproject.toml": f'[project]\nname = "service"\ndependencies = ["{requirement}"]\n',
            "service/__init__.py": "",
            "service/pay.py": PAY,
        },
    )
    return shared, rev


def test_a_function_renamed_since_the_pin_breaks_its_import_and_its_call_in_the_consumer(tmp_path: Path) -> None:
    shared, pinned = pinned_at(tmp_path)
    commit(shared, {"src/shared/api.py": "def bill(amount):\n    return amount\n"})
    found = bump(Workspace.open(tmp_path), "service")
    assert found.consumer == "service"
    [check] = found.pins
    assert (check.pin.dependency, check.pin.rev, check.checked, check.commit) == ("shared", pinned, CHECKED, pinned)
    assert ("service/service/pay.py", 1, "import") in {(one.file, one.line, one.kind) for one in check.breaks}
    assert all("shared/src/shared/api.py::charge" in one.detail for one in check.breaks)
    assert check.leads == ()
    text = render.bump(found)
    assert text.startswith("What the next pin bump breaks in service: 1 pin(s), 1 checked,")
    assert "service/service/pay.py:1 shared.api.charge: " in text


def test_a_changed_signature_is_a_call_whose_arguments_no_longer_fit(tmp_path: Path) -> None:
    shared, _ = pinned_at(tmp_path)
    commit(shared, {"src/shared/api.py": "def charge(amount, currency):\n    return amount\n"})
    [check] = bump(Workspace.open(tmp_path), "service").pins
    assert check.breaks == (
        Break(
            "service/service/pay.py",
            5,
            "misfit",
            "charge",
            "its arguments no longer fit shared/src/shared/api.py::charge: missing currency",
        ),
    )


def test_a_change_that_keeps_what_the_consumer_uses_breaks_nothing(tmp_path: Path) -> None:
    shared, _ = pinned_at(tmp_path)
    later = "def charge(amount):\n    return amount * 2\n\n\ndef refund(amount):\n    return -amount\n"
    commit(shared, {"src/shared/api.py": later})
    [check] = bump(Workspace.open(tmp_path), "service").pins
    assert (check.checked, check.breaks, check.leads) == (CHECKED, (), ())
    assert "no break found" in render.bump(bump(Workspace.open(tmp_path), "service"))


def test_a_bump_extracts_each_file_once_for_both_its_builds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The simplify pass of 0.5.4: the consumer's graph is built twice a pin, at the pin and as read now, and each
    build extracted every file again, though most files hold the same text in both. Each path and text is extracted
    once a bump, its facts kept for every build (`link.closure`'s `kept`); and the simplify pass of 0.5.5: a bump
    starts from the facts the open's builds of the links held (`Workspace.facts`), so only a text they did not read,
    the dependency's at the pin, is extracted."""
    shared, _ = pinned_at(tmp_path)
    commit(shared, {"src/shared/api.py": "def bill(amount):\n    return amount\n"})
    workspace = Workspace.open(tmp_path, use_cache=False)
    extracted: list[tuple[str, str]] = []
    built = sys.modules["codegraph.build"]  # the package's `build` is the function
    real = built.extract

    def counted(path: str, text: str) -> FileFacts:
        extracted.append((path, text))
        return real(path, text)

    monkeypatch.setattr(built, "extract", counted)
    monkeypatch.setattr(codegraph_rag.link, "extract", counted, raising=False)
    [check] = bump(workspace, "service").pins
    assert check.checked == CHECKED and check.breaks
    assert [path for path, _ in extracted] == ["shared/src/shared/api.py"]
    assert not set(extracted) & set(workspace.facts)


def test_a_pin_whose_library_files_are_those_read_now_has_nothing_to_check(tmp_path: Path) -> None:
    """Pinned at HEAD, or at a commit whose library is HEAD's (a test changed since): no build, nothing to check.
    Uncommitted work in the library is what the workspace reads now, so the next bump is checked against it."""
    shared, pinned = pinned_at(tmp_path)
    [check] = bump(Workspace.open(tmp_path), "service").pins
    assert (check.checked, check.commit) == (SAME, pinned)
    commit(shared, {"tests/test_api.py": "import shared.api\n"})
    assert bump(Workspace.open(tmp_path), "service").pins[0].checked == SAME
    write(shared, {"src/shared/api.py": "def bill(amount):\n    return amount\n"})
    [check] = bump(Workspace.open(tmp_path), "service").pins
    assert check.checked == CHECKED and check.breaks


def test_a_pin_to_a_commit_git_has_not_here_is_said_never_guessed(tmp_path: Path) -> None:
    pinned_at(tmp_path, "0123456789abcdef0123456789abcdef01234567")
    found = bump(Workspace.open(tmp_path), "service")
    [check] = found.pins
    assert (check.checked, check.commit, check.breaks) == (UNCHECKED, "", ())
    assert "shared's clone holds no commit 0123456789abcdef0123456789abcdef01234567" in check.why
    assert "not checked" in render.bump(found)


def test_a_library_file_not_parsed_at_the_pin_is_what_the_answer_is_at_least_of(tmp_path: Path) -> None:
    shared, pinned = pinned_at(tmp_path, files={**LIB, "src/shared/broken.py": "def broken(:\n"})
    commit(shared, {"src/shared/broken.py": "def broken():\n    pass\n"})
    found = bump(Workspace.open(tmp_path), "service")
    assert found.pins[0].checked == CHECKED
    said = [render.said(one) for one in found.unknown]
    assert f"shared: at {pinned[:12]}, 1 library file(s) not parsed, e.g. src/shared/broken.py" in "\n".join(said)
    assert "At least: what this answer could not read" in render.bump(found)


def test_a_file_never_read_for_its_name_is_what_the_answer_is_at_least_of(tmp_path: Path) -> None:
    """Review round 1 of 0.5.4: the at-least list took the consumer's `off_path` findings alone, so a file whose name an
    answer cannot print (`discover._printable`), never read, went unsaid, though it may call what the bump breaks. The
    consumer's and each checked dependency's findings of the kinds every other answer follows (`query.FOLLOWED`) are
    said, as `_unparsed` says them for the others."""
    shared, _ = pinned_at(tmp_path)
    commit(shared, {"src/shared/api.py": "def bill(amount):\n    return amount\n", "src/shared/a\u2028b.py": "x = 1\n"})
    commit(tmp_path / "service", {"service/a\u2028pay.py": PAY})
    found = bump(Workspace.open(tmp_path), "service")
    assert found.pins[0].checked == CHECKED
    named = {one.where for one in found.unknown if one.kind == "unparsed" and "cannot print" in one.detail}
    assert named == {"service", "shared"}


def test_a_file_at_the_pin_never_read_for_its_name_is_counted_as_read_at_reads_and_said_at_its_commit(
    tmp_path: Path,
) -> None:
    """Review round 1 of 0.5.4: `read_at` reads a commit's Python files alone, and its finding counted the Markdown and
    configuration files `read` would read too, and named no commit, where `_not_parsed` names the pin's."""
    files = {**LIB, "src/shared/a\u2028b.py": "x = 1\n", "docs/c\u2028d.md": "# d\n"}
    shared, pinned = pinned_at(tmp_path, files=files)
    commit(shared, {"src/shared/api.py": "def bill(amount):\n    return amount\n"})
    found = bump(Workspace.open(tmp_path), "service")
    said = "1 file(s) whose name an answer cannot print as it is, never read, e.g. src/shared/a\\u2028b.py"
    detail = f"at {pinned[:12]}, {said}"
    assert Finding("unparsed", "shared", 0, detail) in found.unknown


def test_a_workspace_made_by_hand_says_its_pin_is_not_checked_never_a_key_error(tmp_path: Path) -> None:
    """Review round 1 of 0.5.4: a `Workspace` made by hand holds no `members` or `unread` (their defaults), and `bump`
    raised KeyError for its git pin; it is said not checked, with why."""
    shared, _ = pinned_at(tmp_path)
    commit(shared, {"src/shared/api.py": "def bill(amount):\n    return amount\n"})
    made = dataclasses.replace(Workspace.open(tmp_path), members={}, unread={})
    [check] = bump(made, "service").pins
    assert check.checked == UNCHECKED and check.why.startswith("shared's folder is not known"), check.why


def test_a_pin_by_a_folder_or_an_index_is_not_checked_and_a_dependency_not_pinned_is_refused(tmp_path: Path) -> None:
    workspace = Workspace.open(editable(tmp_path))
    [check] = bump(workspace, "service").pins
    assert (check.pin.kind, check.checked) == ("editable", UNCHECKED)
    assert "as it is on disk" in check.why
    with pytest.raises(ValueError, match="service pins no repository 'service'; it pins shared"):
        bump(workspace, "service", "service")
    with pytest.raises(ValueError, match="no repository 'elsewhere'"):
        bump(workspace, "elsewhere")
    for number, (requirement, said) in enumerate(
        (
            ("shared-lib>=1", "by index: the code it installs is not read here"),
            ("shared-lib @ git+https://example.invalid/shared", "by git with no commit named"),
        )
    ):
        root = tmp_path / f"other{number}"
        repo(root, "shared", LIB)
        pyproject = f'[project]\nname = "service"\ndependencies = ["{requirement}"]\n'
        repo(root, "service", {"pyproject.toml": pyproject, "service/pay.py": PAY})
        [check] = bump(Workspace.open(root), "service").pins
        assert check.checked == UNCHECKED and check.why.startswith(said), check.why


def test_the_command_line_and_the_mcp_tool_answer_alike(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    shared, _ = pinned_at(tmp_path)
    commit(shared, {"src/shared/api.py": "def bill(amount):\n    return amount\n"})
    assert main(["-C", str(tmp_path), "bump", "service", "shared"]) == DONE
    out = capsys.readouterr().out
    assert out.startswith("What the next pin bump breaks in service:")
    assert main(["-C", str(tmp_path), "--json", "bump", "service"]) == DONE
    held = json.loads(capsys.readouterr().out)
    assert held["consumer"] == "service" and held["pins"][0]["breaks"]
    assert main(["-C", str(tmp_path), "bump", "service", "elsewhere"]) == USAGE
    pytest.importorskip("mcp")
    from codegraph_rag.mcp_server import build_server

    server = build_server(tmp_path)

    async def asked() -> tuple[object, str]:
        tools = {tool.name: tool for tool in await server.list_tools()}
        return tools["pin_bump"], text_of(await server.call_tool("pin_bump", {"consumer": "service"}))

    tool, text = asyncio.run(asked())
    assert (tool.description or "").startswith("Breaking changes on the next pin bump")
    assert tool.annotations.read_only_hint
    assert set(tool.input_schema["properties"]) == {"consumer", "dependency", "limit", "offset"}
    assert text == out.rstrip("\n")


def test_bump_reads_its_names_and_its_options_as_every_other_question_does(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The read-only audit of 2026-12-23, its fixes for the answers, the command line and the MCP server, carried to
    `bump`, which joined beside them: a name copied with whitespace around it is read without it, as an id is; the
    options every command takes go after it too, and its help says what it answers and what each name is."""
    shared, rev = pinned_at(tmp_path)
    commit(shared, {"src/shared/api.py": "def bill(amount):\n    return amount\n"})
    workspace = Workspace.open(tmp_path)
    assert bump(workspace, " service ", "shared\n") == bump(workspace, "service", "shared")
    assert main(["bump", "service", "--json", "--no-cache", "-C", str(tmp_path)]) == DONE
    assert json.loads(capsys.readouterr().out)["pins"][0]["commit"] == rev
    with pytest.raises(SystemExit) as done:
        main(["bump", "--help"])
    out = capsys.readouterr().out
    assert done.value.code == DONE and "breaking changes on the next pin bump" in out
    assert "the consumer repository's name, as repos lists it" in out.replace("\n", " ").replace("  ", " ")


@pytest.mark.skipif(os.name == "nt", reason="a program runs by its shebang on POSIX alone")
def test_a_commit_s_files_are_read_with_no_filter_run_and_no_blob_fetched(tmp_path: Path) -> None:
    """`discover.read_at` reads a commit's files from git's objects with `blobs`' guards: `ls-tree` and `cat-file` run
    no filter or textconv, and no transport is allowed, so a blob a partial clone lacks is never fetched (its fetch ran
    the repository's own `core.sshCommand`, 0.4.1): that file is said unread, the rest read."""
    files = {**LIB, ".gitattributes": "*.py filter=evil diff=evil\n", "src/shared/more.py": "x = 1\n"}
    source = repo(tmp_path / "source", "shared", files)
    (source / "src" / "shared" / "link.py").symlink_to("api.py")  # a link: listed, never followed
    first = commit(source, {})
    commit(source, {"src/shared/more.py": "x = 2\n"})
    root = partial_clone(source, tmp_path / "ws" / "shared")
    for path in ("src/shared/api.py", "src/shared/__init__.py", "pyproject.toml"):
        git(root, "cat-file", "blob", f"{first}:{path}")  # fetched: `more.py` at `first` is not
    program, marker = tripwire(tmp_path, "program", then="cat")
    for key in ("filter.evil.clean", "filter.evil.smudge", "filter.evil.process", "diff.evil.textconv"):
        git(root, "config", key, str(program))
    ssh, _ = tripwire(tmp_path, "ssh", then="exit 1")
    git(root, "config", "core.sshCommand", str(ssh))
    git(root, "config", "remote.origin.url", "ssh://example.invalid/shared")
    read = discover.read_at(discover.Member("shared", root), first)
    assert read is not None and read.commit == first
    assert read.files == {"src/shared/__init__.py": "", "src/shared/api.py": LIB["src/shared/api.py"]}
    assert read.unread == {
        "src/shared/link.py": discover.LINK,
        "src/shared/more.py": discover.MISSING_BLOB,
        "tests/test_api.py": discover.MISSING_BLOB,
    }
    assert read.pyproject == LIB["pyproject.toml"]
    assert not marker.exists()
    asked = ["git", "-C", str(root), "-c", "protocol.allow=never", "cat-file", "-e", f"{first}:src/shared/more.py"]
    assert subprocess.run(asked, capture_output=True, check=False).returncode != 0  # still missing: never fetched
    assert discover.read_at(discover.Member("shared", root), "--output=x") is None
