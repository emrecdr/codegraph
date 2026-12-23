"""`impact` read from git's diff (`impact_of_diff`, `impact REPO --diff`): each changed line of code mapped to the
innermost definition holding it, on each side of the diff; a file added, deleted or renamed, or no Python, said and
never guessed; and git run so that nothing a repository configures runs and nothing in it is written."""

from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

import pytest
from rag_helpers import SHARED, commit, git, partial_clone, repo, service, text_of, tripwire, write

from codegraph_rag import ChangedFile, Workspace, discover, impact_of_diff, render
from codegraph_rag.cli import DONE, USAGE, main
from codegraph_rag.discover import diff

CORE = (
    "import os\n"  # 1
    "\n"
    "\n"
    "def first():\n"  # 4
    "    return 1\n"  # 5
    "\n"
    "\n"
    "def second():\n"  # 8
    "    return 2\n"  # 9
    "\n"
    "\n"
    "class Engine:\n"  # 12
    "    def run(self):\n"  # 13
    "        return first()\n"  # 14
)
LIB = {
    "pkg/__init__.py": "",
    "pkg/core.py": CORE,
    "pkg/api.py": "from pkg.core import first\n\n\ndef serve():\n    return first()\n",
    "pkg/other.py": "from pkg.core import second\n\n\ndef use():\n    return second()\n",
    "tests/test_api.py": "from pkg.api import serve\n\n\ndef test_serve():\n    assert serve() == 1\n",
    "README.md": "# lib\n",
}


def lib(tmp_path: Path) -> Path:
    return repo(tmp_path, "lib", LIB)


def changed(tmp_path: Path, revisions: str = "HEAD") -> dict[str, ChangedFile]:
    return {one.file: one for one in impact_of_diff(Workspace.open(tmp_path), "lib", revisions).files}


def test_an_edit_inside_a_function_names_that_function_and_narrows_its_file(tmp_path: Path) -> None:
    root = lib(tmp_path)
    write(root, {"pkg/core.py": CORE.replace("return 1", "return 10")})
    found = impact_of_diff(Workspace.open(tmp_path), "lib")
    assert (found.base, found.head) == (git(root, "rev-parse", "HEAD"), "")
    assert found.files == (ChangedFile("lib/pkg/core.py", "modified", definitions=("lib/pkg/core.py::first",)),)
    assert found.impact is not None and found.impact.symbols == ("lib/pkg/core.py::first",)
    (reached,) = found.impact.repos
    assert [one.file for one in reached.files] == ["lib/pkg/api.py"]  # other.py takes `second` alone
    assert reached.tests == ("lib/tests/test_api.py",)


def test_a_hunk_spanning_two_functions_names_both_and_a_method_not_its_class(tmp_path: Path) -> None:
    root = lib(tmp_path)
    edited = CORE.replace("    return 1\n\n\ndef second():\n", "    return 11\ndef second(x=0):\n")
    write(root, {"pkg/core.py": edited.replace("return first()", "return second()")})
    assert git(root, "diff", "-U0", "HEAD").count("\n@@ ") == 2  # one hunk over first's end and second's head
    (one,) = changed(tmp_path).values()
    assert one.definitions == (
        "lib/pkg/core.py::Engine.run",
        "lib/pkg/core.py::first",
        "lib/pkg/core.py::second",
    )
    assert not one.whole and not one.left


def test_a_change_outside_every_definition_follows_the_file_whole(tmp_path: Path) -> None:
    """Code at a module's top runs at import, so every importer is reached, whichever definition it takes."""
    root = lib(tmp_path)
    write(root, {"pkg/core.py": CORE.replace("import os", "import sys").replace("return 2", "return 20")})
    found = impact_of_diff(Workspace.open(tmp_path), "lib")
    (one,) = found.files
    assert one.definitions == ("lib/pkg/core.py::second",)
    assert one.whole.startswith("line 1 changes code outside its definitions")
    assert found.impact is not None and found.impact.symbols == ()
    assert [one.file for one in found.impact.repos[0].files] == ["lib/pkg/api.py", "lib/pkg/other.py"]


def test_only_comments_and_blank_lines_changed_is_said_and_not_followed(tmp_path: Path) -> None:
    root = lib(tmp_path)
    write(root, {"pkg/core.py": CORE.replace("    return 1\n", "    # one\n    return 1\n\n")})
    found = impact_of_diff(Workspace.open(tmp_path), "lib")
    assert found.files == (
        ChangedFile(
            "lib/pkg/core.py", "modified", left="only blank lines and comments changed: nothing runs otherwise"
        ),
    )
    assert found.impact is None


def test_a_definition_the_change_removes_follows_its_file_whole(tmp_path: Path) -> None:
    """Read on the side it was: the old text's own definitions, as the graph holds the new one's alone."""
    root = lib(tmp_path)
    write(root, {"pkg/core.py": CORE.replace("def second():\n    return 2\n\n\n", "")})
    (one,) = changed(tmp_path).values()
    assert one.whole == "lib/pkg/core.py::second is no longer defined here: what used it is followed by file"


def test_a_new_file_tracked_or_not_is_said_added_and_followed_whole(tmp_path: Path) -> None:
    root = lib(tmp_path)
    write(root, {"pkg/new.py": "from pkg.core import first\n", "pkg/staged.py": "X = 1\n"})
    git(root, "add", "pkg/staged.py")
    found = changed(tmp_path)
    assert found["lib/pkg/new.py"] == ChangedFile("lib/pkg/new.py", "added", whole="added: every line is new")
    assert found["lib/pkg/staged.py"] == ChangedFile("lib/pkg/staged.py", "added", whole="added: every line is new")


def test_a_deleted_file_is_said_and_never_followed(tmp_path: Path) -> None:
    root = lib(tmp_path)
    (root / "pkg" / "other.py").unlink()
    found = impact_of_diff(Workspace.open(tmp_path), "lib")
    assert found.files == (
        ChangedFile(
            "lib/pkg/other.py",
            "deleted",
            left="deleted: what imported it is not followed, as the graph holds it no more",
        ),
    )
    assert found.impact is None


def test_a_renamed_file_is_said_with_its_old_name_and_followed_whole(tmp_path: Path) -> None:
    root = lib(tmp_path)
    git(root, "mv", "pkg/other.py", "pkg/renamed.py")
    (one,) = changed(tmp_path).values()
    assert one == ChangedFile(
        "lib/pkg/renamed.py",
        "renamed",
        was="lib/pkg/other.py",
        whole="renamed from pkg/other.py: what imported it by that name is not followed",
    )


def test_a_file_of_another_language_is_said_and_one_saying_how_code_runs_too(tmp_path: Path) -> None:
    root = lib(tmp_path)
    write(root, {"README.md": "# lib, edited\n"})
    found = impact_of_diff(Workspace.open(tmp_path), "lib")
    assert found.files == (ChangedFile("lib/README.md", "modified", left="not Python: not followed"),)
    assert found.impact is None
    write(root, {"pytest.ini": "[pytest]\npythonpath = src\n"})
    said = changed(tmp_path)["lib/pytest.ini"].left
    assert said == "says how the code runs: how it changes what imports resolve to is not followed"


@pytest.mark.skipif(os.name == "nt", reason="Windows holds no control character in a file's name")
def test_a_changed_file_whose_name_holds_a_control_character_is_said_escaped(tmp_path: Path) -> None:
    """An outside report on 0.4.1: git's diff names a file the workspace never reads (`discover`), and the answer
    printed its name, or the name a renamed file had, raw: a newline forged a line, an escape character reached a
    terminal."""
    root = lib(tmp_path)
    commit(root, {"pkg/a\nforged.py": "x = 1\n", "pkg/b\x1b[2J.py": "def spare():\n    return 3\n"})
    write(root, {"pkg/a\nforged.py": "x = 2\n"})
    git(root, "mv", "pkg/b\x1b[2J.py", "pkg/clear.py")
    text = render.diff(impact_of_diff(Workspace.open(tmp_path), "lib"))
    assert "lib/pkg/a\\nforged.py (not in the graph" in text and "renamed from pkg/b\\x1b[2J.py:" in text
    assert not re.search(r"[\x00-\x09\x0b-\x1f\x7f-\x9f]", text) and "\nforged" not in text


def test_a_range_of_commits_is_read_from_git_s_objects_and_its_end_tells_each_pin(tmp_path: Path) -> None:
    """The range maps its lines on its own texts, never the working tree's, which moved on; a git pin holds the
    change once it holds the range's end."""
    shared = repo(tmp_path, "shared", SHARED)
    base = git(shared, "rev-parse", "HEAD")
    models = SHARED["src/shared/models.py"]
    held = commit(shared, {"src/shared/models.py": models.replace("return 0", "return 1")})
    repo(tmp_path, "service", service(f"shared-lib @ git+https://example.invalid/shared@{held}"))
    later = commit(shared, {"src/shared/models.py": models.replace("return 0", "return 2")})
    write(shared, {"src/shared/models.py": f"import os\n\n\n{models}"})  # every line moved down in the work
    workspace = Workspace.open(tmp_path)
    found = impact_of_diff(workspace, "shared", f"{base}..{held}")
    assert (found.base, found.head) == (base, held)
    assert [one.definitions for one in found.files] == [("shared/src/shared/models.py::Order.total",)]
    assert found.impact is not None
    assert {one.repo: one.reach for one in found.impact.repos}["service"] == "now"
    late = impact_of_diff(workspace, "shared", f"{held}..")
    assert late.head == later and late.impact is not None
    assert {one.repo: one.reach for one in late.impact.repos}["service"] == "on the next pin bump"


def test_a_revision_against_the_work_and_paths_git_quotes(tmp_path: Path) -> None:
    root = lib(tmp_path)
    base = git(root, "rev-parse", "HEAD")
    commit(root, {"pkg/with space.py": "def spaced():\n    return 1\n", "pkg/ünï.py": "def wide():\n    return 1\n"})
    write(root, {"pkg/with space.py": "def spaced():\n    return 2\n", "pkg/ünï.py": "def wide():\n    return 2\n"})
    found = changed(tmp_path)
    assert found["lib/pkg/with space.py"].definitions == ("lib/pkg/with space.py::spaced",)
    assert found["lib/pkg/ünï.py"].definitions == ("lib/pkg/ünï.py::wide",)
    since = changed(tmp_path, base)  # against the base: both added since, whole
    assert {one.change for one in since.values()} == {"added"}


def test_a_repository_rooted_below_its_git_top_reads_its_own_paths(tmp_path: Path) -> None:
    top = repo(tmp_path / "mono", "top", {"pkg/lib/a.py": "def a():\n    return 1\n", "elsewhere.py": ""})
    write(top, {"pkg/lib/a.py": "def a():\n    return 2\n", "elsewhere.py": "x = 1\n"})
    found = diff(top / "pkg", "HEAD")
    assert [(one.status, one.path) for one in found.changes] == [("M", "lib/a.py")]


def test_a_revision_that_reads_as_an_option_or_names_no_commit_is_refused(tmp_path: Path) -> None:
    """A lone surrogate, which UTF-8 cannot encode, raised UnicodeEncodeError from the call that runs git, past
    `impact`'s own check of its commit, which no other revision went through (the simplify pass of 0.5.5): every
    revision is checked where git is given it (`discover._revision`)."""
    root = lib(tmp_path)
    written = tmp_path / "pwned.txt"
    workspace = Workspace.open(tmp_path)
    for given in (
        f"--output={written}",
        f"HEAD..--output={written}",
        "nosuch",
        "HEAD...HEAD",
        "\ud800",
        "HEAD..\udce9",
    ):
        with pytest.raises(ValueError, match=r"names no commit|symmetric"):
            impact_of_diff(workspace, "lib", given)
    assert not written.exists()
    assert impact_of_diff(workspace, "lib", "HEAD..HEAD").files == ()
    assert impact_of_diff(workspace, "lib", f"{git(root, 'rev-parse', 'HEAD')[:7]}..HEAD").files == ()


@pytest.mark.skipif(os.name == "nt", reason="a program runs by its shebang on POSIX alone")
def test_nothing_a_repository_configures_runs_and_nothing_in_it_is_written(tmp_path: Path) -> None:
    """Each was reproduced with git itself (the probe below): a filter's clean and process commands, chosen by
    `.gitattributes` or `.git/info/attributes`, run when the working tree is compared; porcelain `git diff` rewrote
    `.git/index` for a file whose stat alone changed, `--no-optional-locks` or not. And `diff.external`, a diff
    driver's command and textconv, a pager and the fsmonitor are each a program a repository names."""
    root = lib(tmp_path)
    commit(root, {".gitattributes": "*.py filter=evil diff=evil\n"})  # before any program is configured
    (root / ".git" / "info").mkdir(exist_ok=True)
    (root / ".git" / "info" / "attributes").write_text("*.py filter=other\n")
    program, marker = tripwire(tmp_path, "program", then="cat")
    for key in (
        "filter.evil.clean",
        "filter.other.process",
        "diff.external",
        "diff.evil.command",
        "diff.evil.textconv",
        "core.pager",
        "core.fsmonitor",
    ):
        git(root, "config", key, str(program))
    hook = root / ".git" / "hooks" / "post-index-change"
    hook.write_text(f"#!/bin/sh\ntouch {marker}\n")
    hook.chmod(0o755)
    index = root / ".git" / "index"
    before = index.stat().st_mtime_ns
    os.utime(root / "pkg" / "api.py", ns=(before + 10**9, before + 10**9))  # a stat alone changed: no change
    write(root, {"pkg/core.py": CORE.replace("return 2", "return 20")})
    subprocess.run(["git", "-C", str(root), "diff", "HEAD"], capture_output=True, check=False)
    assert marker.exists() and index.stat().st_mtime_ns != before  # the probe: git itself runs and writes
    marker.unlink()
    os.utime(root / "pkg" / "api.py", ns=(before + 2 * 10**9, before + 2 * 10**9))
    before = index.stat().st_mtime_ns
    found = changed(tmp_path)
    assert list(found) == ["lib/pkg/core.py"] and found["lib/pkg/core.py"].definitions == ("lib/pkg/core.py::second",)
    assert not marker.exists()
    assert index.stat().st_mtime_ns == before


@pytest.mark.skipif(os.name == "nt", reason="a program runs by its shebang on POSIX alone")
def test_a_partial_clone_fetches_no_missing_blob_and_runs_no_ssh_command_of_its_own(tmp_path: Path) -> None:
    """Probed: a blob a partial clone lacks was fetched as the patch needed it, running the repository's own
    `core.sshCommand`; `protocol.allow=never` refuses every transport, so the diff fails, said."""
    source = lib(tmp_path / "source")
    first = git(source, "rev-parse", "HEAD")
    later = commit(source, {"pkg/core.py": CORE.replace("return 1", "return 10")})
    root = partial_clone(source, tmp_path / "ws" / "lib")
    program, marker = tripwire(tmp_path, "ssh", then="exit 1")
    git(root, "config", "core.sshCommand", str(program))
    git(root, "config", "remote.origin.url", "ssh://example.invalid/lib")
    with pytest.raises(ValueError, match="git could not read the diff"):
        diff(root, f"{first}..{later}")
    assert not marker.exists()


@pytest.mark.skipif(os.name == "nt", reason="a program runs by its shebang on POSIX alone")
def test_a_partial_clone_s_blobs_are_read_at_once_and_one_missing_is_its_own_alone(tmp_path: Path) -> None:
    """The blobs a diff maps are read by one `cat-file --batch` (`discover.blobs`), which git 2.56 ends whole, exit
    128, at a blob a partial clone lacks (probed): each is then read alone, so the range answers as the full repository
    does, a missing blob is its own alone, and nothing is fetched or run."""
    source = lib(tmp_path / "source")
    old = commit(source, {"pkg/other.py": LIB["pkg/other.py"].replace("use()", "use_it()")})
    first = git(source, "rev-parse", "HEAD")
    later = commit(source, {"pkg/core.py": CORE.replace("return 1", "return 10")})
    root = partial_clone(source, tmp_path / "ws" / "lib")
    git(root, "reset", "-q", "--hard")  # the files at `later`, fetched
    kept = git(root, "rev-parse", f"{first}:pkg/core.py")
    git(root, "cat-file", "blob", kept)  # the text `first` had, fetched: the diff's both sides are here
    missing = git(root, "rev-parse", f"{old}~1:pkg/other.py")  # never fetched
    program, marker = tripwire(tmp_path, "ssh", then="exit 1")
    git(root, "config", "core.sshCommand", str(program))
    git(root, "config", "remote.origin.url", "ssh://example.invalid/lib")
    assert changed(tmp_path / "ws", f"{first}..{later}") == changed(tmp_path / "source", f"{first}..{later}")
    one_by_one = {name: discover.blob(root, name) for name in (kept, missing)}
    assert one_by_one == {kept: CORE, missing: None}
    assert discover.blobs(root, [kept, missing, "not-an-id"]) == {kept: CORE}
    assert not marker.exists()
    asked = ["git", "-C", str(root), "-c", "protocol.allow=never", "cat-file", "-e", missing]
    assert subprocess.run(asked, capture_output=True, check=False).returncode != 0  # still missing: never fetched


@pytest.mark.skipif(os.name == "nt", reason="a program runs by its shebang on POSIX alone")
def test_a_submodule_is_never_asked_whether_it_changed(tmp_path: Path) -> None:
    """Probed: comparing the working tree, git ran `git status` in a submodule, which ran the submodule's own clean
    filter; a submodule is no Python file of the repository, so none is asked."""
    inner = repo(tmp_path / "elsewhere", "inner", {"x.py": "x = 1\n"})
    root = lib(tmp_path)
    git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(inner), "inner")
    git(root, "commit", "-q", "-m", "submodule")
    program, marker = tripwire(tmp_path, "clean", then="cat")
    git(root / "inner", "config", "filter.evil.clean", str(program))
    info = Path(git(root / "inner", "rev-parse", "--absolute-git-dir")) / "info"
    info.mkdir(exist_ok=True)
    (info / "attributes").write_text("* filter=evil\n")
    write(root / "inner", {"x.py": "x = 2\n"})
    subprocess.run(["git", "-C", str(root), "diff-index", "HEAD"], capture_output=True, check=False)
    assert marker.exists()  # the probe: git itself asks the submodule, which runs its filter
    marker.unlink()
    assert diff(root, "HEAD").changes == ()
    assert not marker.exists()


def test_the_command_line_reads_a_diff_and_refuses_one_asked_wrongly(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = lib(tmp_path)
    write(root, {"pkg/core.py": CORE.replace("return 1", "return 10"), "README.md": "# edited\n"})
    assert main(["-C", str(tmp_path), "impact", "lib", "--diff"]) == DONE
    out = capsys.readouterr().out
    assert out.startswith("The diff of lib: the working tree against ")
    assert "\nNot followed:\n  lib/README.md (not Python: not followed)\n" in out
    assert "\nBy definition:\n  lib/pkg/core.py::first\n" in out
    assert "A change to lib/pkg/core.py:" in out
    assert main(["-C", str(tmp_path), "--json", "impact", "lib", "--diff", "HEAD"]) == DONE
    answer = json.loads(capsys.readouterr().out)
    assert answer["impact"]["symbols"] == ["lib/pkg/core.py::first"] and answer["head"] == ""
    for asked in (["lib"], ["lib", "pkg/core.py", "--diff"], ["lib", "--diff", "--commit", "abc"]):
        assert main(["-C", str(tmp_path), "impact", *asked]) == USAGE
    assert "give the changed files" in capsys.readouterr().err


def test_the_mcp_tool_reads_a_diff_and_says_what_it_is_at_least_of(tmp_path: Path) -> None:
    pytest.importorskip("mcp")
    from codegraph_rag.mcp_server import build_server

    root = lib(tmp_path)
    write(root, {"pkg/core.py": CORE.replace("return 1", "return 10")})
    server = build_server(tmp_path)

    async def asked() -> tuple[dict, str]:
        tools = {tool.name: tool for tool in await server.list_tools()}
        found = await server.call_tool("impact_of_diff", {"repo": "lib"})
        return tools, text_of(found)

    tools, text = asyncio.run(asked())
    tool = tools["impact_of_diff"]
    assert set(tool.input_schema["properties"]) == {"repo", "base", "limit", "offset", "detailed"}
    assert "at least" in (tool.description or "").lower()
    assert "\nBy definition:\n  lib/pkg/core.py::first\n" in text


@pytest.mark.skipif(os.name == "nt", reason="a program runs by its shebang on POSIX alone")
def test_a_pyproject_at_a_commit_runs_nothing_a_repository_configures_and_fetches_nothing(tmp_path: Path) -> None:
    """A git pin by a name no repository has now reads a pyproject.toml at its commit (`discover.pyprojects`, the
    outside report on 0.4.1), with `blobs`' guards: `cat-file` runs no filter or textconv unless asked, and no transport
    is allowed, so a blob a partial clone lacks is never fetched (its fetch ran the repository's own `core.sshCommand`,
    0.4.1): git cannot say what that commit declared, and no pin is found by it. Its batch ends whole at the missing
    blob, so each is read alone, and the one here is read."""
    files = {**SHARED, ".gitattributes": "pyproject.toml filter=evil diff=evil\n"}
    source = repo(tmp_path / "source", "lib", files)
    first = git(source, "rev-parse", "HEAD")
    later = commit(source, {"pyproject.toml": SHARED["pyproject.toml"].replace("Shared_Lib", "shared-core")})
    root = partial_clone(source, tmp_path / "ws" / "lib")
    git(root, "cat-file", "blob", f"{first}:pyproject.toml")  # fetched: `first`'s is here, `later`'s is not
    program, marker = tripwire(tmp_path, "program", then="cat")
    for key in ("filter.evil.clean", "filter.evil.smudge", "filter.evil.process", "diff.evil.textconv"):
        git(root, "config", key, str(program))
    ssh, _ = tripwire(tmp_path, "ssh", then="exit 1")
    git(root, "config", "core.sshCommand", str(ssh))
    git(root, "config", "remote.origin.url", "ssh://example.invalid/lib")
    assert discover.pyprojects(root, [first, later]) == {first: SHARED["pyproject.toml"]}
    assert not marker.exists()
    asked = ["git", "-C", str(root), "-c", "protocol.allow=never", "cat-file", "-e", f"{later}:pyproject.toml"]
    assert subprocess.run(asked, capture_output=True, check=False).returncode != 0  # still missing: never fetched
