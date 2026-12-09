"""The documents to check: each Markdown file's code spans linked exactly to its repository's definitions and files
(`docs.py`), read as git lists them (`discover`), cached, and listed by `impact` apart from what the change reaches,
never in the search index."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from dataclasses import replace
from pathlib import Path

import pytest
from rag_helpers import SHARED, commit, editable, repo, write

from codegraph import build
from codegraph_rag import Workspace, find, impact, link, render
from codegraph_rag import workspace as workspace_module
from codegraph_rag.cache import folder_of
from codegraph_rag.cli import main
from codegraph_rag.discover import members, read
from codegraph_rag.docs import Citation, citations
from codegraph_rag.query import Impact, RepoImpact

MODELS = (
    "class Order:\n    def refund(self):\n        pass\n\n    def total(self):\n        return 0\n\n\n"
    "class Other:\n    def total(self):\n        return 1\n\n\n"
    "def make_order():\n    pass\n\n\ndef run():\n    pass\n\n\ndef runLater():\n    pass\n"
)
CODE = {
    "pkg/__init__.py": "",
    "pkg/models.py": MODELS,
    "pkg/store.py": "def save_all():\n    pass\n",
    "tools/store.py": "",
}


def cited(docs: dict[str, str], code: dict[str, str] = CODE) -> set[tuple[str, int, str]]:
    return {(one.doc, one.line, one.target) for one in citations(build(code, commit="x"), docs)}


def test_a_span_names_one_definition_module_or_file_exactly_or_nothing() -> None:
    """Graphify's markdown_resolution.py, adapted to `Graph.definition`: a span is kept only where it names exactly one
    target, once per document at its first line. Never a name two definitions share (`total`), a builtin, a dotted
    name whose qualifiers disagree with the definition (`Other.refund`), prose (a space), or a fenced block's text."""
    text = (
        "# Guide\n"
        "`Order` and `make_order()` and `pkg.models.Order.total`.\n"
        "`pkg.store` and `pkg/models.py::Order.total` and `models.py` and ``models.Order``.\n"
        "`store.py` `total` `len` `Order.missing` `Other.refund` `orders.Order` `two words` `save_all(x)`\n"
        "```python\n`save_all`\n```\n"
    )
    assert citations(build(CODE, commit="x"), {"README.md": text}) == (
        Citation("README.md", 2, "pkg/models.py::Order"),
        Citation("README.md", 2, "pkg/models.py::Order.total"),
        Citation("README.md", 2, "pkg/models.py::make_order"),
        Citation("README.md", 3, "pkg/models.py"),
        Citation("README.md", 3, "pkg/store.py"),
    )


def test_a_bare_method_needs_its_class_cited_in_its_section_or_one_enclosing_it() -> None:
    """Graphify's `_code_span_mention` guard: `refund` is a word of prose too, so it names `Order.refund` only where
    the section, or one holding it, or the page, cites `Order`; a sibling section's does not count."""
    text = "# Carts\n`refund` here.\n# Orders\n`Order` holds lines.\n## Refunds\n`refund` gives money back.\n"
    on_page = "`Order` first.\n\n# Later\n\n`refund` then.\n"
    assert cited({"a.md": text, "b.md": on_page}) == {
        ("a.md", 4, "pkg/models.py::Order"),
        ("a.md", 6, "pkg/models.py::Order.refund"),
        ("b.md", 1, "pkg/models.py::Order"),
        ("b.md", 5, "pkg/models.py::Order.refund"),
    }


def test_a_bare_one_word_name_needs_its_file_or_another_of_its_definitions_cited_there() -> None:
    """`run` is prose until its file, or another definition of its file, is cited in the section or one holding it;
    a name with an underscore or in camelCase (`make_order`, `runLater`) is no word of prose, and names alone."""
    text = "# Running\n`run` starts.\n# Making\n`make_order` makes one.\n`run` starts.\n"
    by_file = "`pkg/models.py` holds `run`.\n"
    camel = "`runLater` waits.\n"
    assert cited({"a.md": text, "b.md": by_file, "c.md": camel}) == {
        ("a.md", 4, "pkg/models.py::make_order"),
        ("a.md", 5, "pkg/models.py::run"),
        ("b.md", 1, "pkg/models.py"),
        ("b.md", 1, "pkg/models.py::run"),
        ("c.md", 1, "pkg/models.py::runLater"),
    }


def test_a_path_is_read_from_the_document_s_folder_then_whole_then_by_a_unique_end() -> None:
    """Graphify's `_match_cited_file`: a path relative to the document first; one written `./` or `../` is that alone;
    else the path whole; else the one file it ends, at a folder's edge. Two files that end so name nothing."""
    code = {"src/pkg/a.py": "", "src/pkg/b.py": "", "tools/b.py": "", "docs/helper.py": ""}
    docs = {
        "docs/up.md": "`../src/pkg/a.py`",
        "docs/here.md": "`./helper.py`",
        "docs/not_here.md": "`./a.py`",
        "whole.md": "`src/pkg/b.py`",
        "end.md": "`pkg/a.py`",
        "two.md": "`b.py`",
        "cut.md": "`kg/a.py`",
    }
    assert cited(docs, code) == {
        ("docs/up.md", 1, "src/pkg/a.py"),
        ("docs/here.md", 1, "docs/helper.py"),
        ("whole.md", 1, "src/pkg/b.py"),
        ("end.md", 1, "src/pkg/a.py"),
    }


def test_a_markdown_link_to_a_python_file_is_read_as_a_path_is() -> None:
    """The prototype read `.py` links too: a link names its file as a backticked path does, its anchor and query string
    left out (`x.py#L10` is `x.py`); never an image's, an external URL's, another kind of file's, or a link inside a
    code span. In adk-spec's research notes, 101 links are written from the repository's top (`adk_spec/domain/
    model.py#L153`), which the path whole names."""
    docs = {
        "docs/up.md": "See [the models](../pkg/models.py) first.",
        "docs/whole.md": '[store](pkg/store.py#L3) and [tools](tools/store.py?plain=1#L1 "the tool")',
        "docs/end.md": "[models][x] then [models](models.py).",
        "docs/none.md": (
            "![image](pkg/models.py) [remote](https://example.com/pkg/models.py) [two](store.py) [read](README.md)\n"
            "`[in code](pkg/models.py)` [a]b](pkg/models.py) [space](pkg/models.py extra)"
        ),
    }
    assert cited(docs) == {
        ("docs/up.md", 1, "pkg/models.py"),
        ("docs/whole.md", 1, "pkg/store.py"),
        ("docs/whole.md", 1, "tools/store.py"),
        ("docs/end.md", 1, "pkg/models.py"),
    }


def test_a_link_vouches_for_a_bare_name_in_its_section_as_a_cited_path_does() -> None:
    text = "# Models\n[the models](pkg/models.py) define `run`.\n# Elsewhere\n`refund` alone.\n"
    assert cited({"README.md": text}) == {("README.md", 2, "pkg/models.py"), ("README.md", 2, "pkg/models.py::run")}


def test_a_line_of_many_brackets_is_read_in_time() -> None:
    """The prototype's link pattern scanned to the line's end from each `[`: 2.8 s for a line of 80,000, growing with
    the square of the line. Each bracket is met once now."""
    lines = ["[" * 300_000, "](" * 200_000, '](a "' * 100_000, "[x](" * 100_000, "[see](pkg/store.py)"]
    started = time.perf_counter()
    found = cited({"big.md": "\n".join(lines)})
    assert time.perf_counter() - started < 5.0
    assert found == {("big.md", 5, "pkg/store.py")}


def test_a_line_of_many_backticks_is_read_in_time_and_lines_end_as_markdown_ends_them() -> None:
    """A code span closes at the next run of as many backticks, as CommonMark reads one. The prototype's pattern, with
    a backreference, took 4 s for a line of 420 KB, growing faster than the line: runs no later run matches are read
    once each now. A line ends at LF, CRLF or a lone CR."""
    line = " ".join("`" * n for n in range(1, 1500)) + " " + "x" * 100_000
    started = time.perf_counter()
    found = cited({"big.md": f"{line}\r\n`Order`\r`make_order`\n"})
    assert time.perf_counter() - started < 5.0
    assert found == {("big.md", 2, "pkg/models.py::Order"), ("big.md", 3, "pkg/models.py::make_order")}


def test_discover_reads_the_markdown_files_git_lists_and_withholds_as_the_manifest_says(tmp_path: Path) -> None:
    root = repo(tmp_path, "r", {".gitignore": "ignored.md\n", "a.py": "", "README.md": "# r\n", "docs/Guide.MD": "g"})
    write(root, {"untracked.md": "u", "ignored.md": "i", "secret.md": "s", "notes.txt": "n"})
    (root / "latin.md").write_bytes(b"\xe9\n")
    withheld = replace(members(tmp_path)[0][0], withhold=("secret.md",))
    source = read(withheld)
    assert sorted(source.docs) == ["README.md", "docs/Guide.MD", "untracked.md"]
    assert source.unread == {} and sorted(source.files) == ["a.py"]  # a document is never a file of the graph
    write(root, {"README.md": "# r, edited\n"})
    edited = read(withheld)  # the documents have a label of their own: an edited one is linked again, alone
    assert edited.commit == source.commit and edited.docs_label != source.docs_label


@pytest.mark.skipif(os.name == "nt", reason="a symbolic link needs a privilege on Windows")
def test_a_document_that_is_a_link_is_never_followed(tmp_path: Path) -> None:
    outside = tmp_path / "outside.md"
    outside.write_text("`Order`\n")
    root = repo(tmp_path, "r", {"a.py": ""}, commit=False)
    (root / "README.md").symlink_to(outside)
    assert read(members(tmp_path)[0][0]).docs == {}


def documented(tmp_path: Path) -> Path:
    """The editable workspace, with documents in shared naming its code, and one in service."""
    workspace = editable(tmp_path)
    models = SHARED["src/shared/models.py"] + "\n\ndef make_order():\n    return Order()\n"
    docs = {
        "src/shared/models.py": models,
        "src/shared/extra.py": "def helper_fn():\n    pass\n",
        "README.md": "# Shared\n\nThe `Order` class keeps a customer's order.\n",
        "docs/api.md": "`total` alone is a word.\n\n`Order.total` sums it.\n",
        "docs/make.md": "`make_order` makes one.\n",
        "docs/files.md": "# Files\n\n`src/shared/models.py` holds them.\n",
        "docs/extra.md": "`helper_fn` helps. The `Order` too.\n",
    }
    commit(workspace / "shared", docs)
    commit(workspace / "service", {"README.md": "`Big` and `shared.models`\n"})
    return workspace


def test_impact_lists_the_documents_naming_a_changed_file_or_definition_apart(tmp_path: Path) -> None:
    """Measured over 1,010 commits of three repositories: a document named so changed in the same commit for 0.12 of
    those listed, and 0.73 of the documents a commit changed were listed. Each at its first such line, apart from the
    files and tests the change reaches, as the tests named in a string are; in the changed repository alone, as a
    document is read against its own repository's graph."""
    workspace = Workspace.open(documented(tmp_path))
    by_repo = {one.repo: one for one in impact(workspace, {"shared": ["src/shared/models.py"]}).repos}
    assert by_repo["shared"].docs == (
        "shared/README.md:3",
        "shared/docs/api.md:3",
        "shared/docs/extra.md:1",
        "shared/docs/files.md:3",
        "shared/docs/make.md:1",
    )
    assert by_repo["service"].docs == ()
    assert not any(one.file.endswith(".md") for one in by_repo["shared"].files)
    extra = impact(workspace, {"shared": ["src/shared/extra.py"]}).repos
    assert {one.repo: one.docs for one in extra}["shared"] == ("shared/docs/extra.md:1",)


def test_given_definitions_only_documents_naming_them_or_their_class_are_listed(tmp_path: Path) -> None:
    """As `symbols` narrow what an import takes (`_takes`): a document naming the definition, one inside it, or the
    class holding it, never the file alone nor another definition of it; another changed file counts whole."""
    workspace = Workspace.open(documented(tmp_path))
    changes = {"shared": ["src/shared/models.py"]}
    total = impact(workspace, changes, symbols=["src/shared/models.py::Order.total"]).repos
    assert {one.repo: one.docs for one in total}["shared"] == (
        "shared/README.md:3",
        "shared/docs/api.md:3",
        "shared/docs/extra.md:1",
    )
    made = impact(workspace, changes, symbols=["src/shared/models.py::make_order"]).repos
    assert {one.repo: one.docs for one in made}["shared"] == ("shared/docs/make.md:1",)
    both = {"shared": ["src/shared/models.py", "src/shared/extra.py"]}
    whole = impact(workspace, both, symbols=["src/shared/models.py::make_order"]).repos
    assert {one.repo: one.docs for one in whole}["shared"] == ("shared/docs/extra.md:1", "shared/docs/make.md:1")


def test_documents_never_enter_the_search_index(tmp_path: Path) -> None:
    """Tried for 0.4.0: documents' words in the index lost 0.047 of MRR. Their spans are links, never words."""
    workspace = documented(tmp_path)
    write(workspace / "shared", {"docs/zebra.md": "Zebra stripes: `zebra_stripes`, `Order`.\n"})
    opened = Workspace.open(workspace)
    assert find(opened, "zebra stripes") == []
    assert not any(one.endswith(".md") for one in opened.files)
    reached = impact(opened, {"shared": ["src/shared/models.py"]}).repos
    assert "shared/docs/zebra.md:1" in {one.repo: one.docs for one in reached}["shared"]


def test_the_documents_links_are_cached_and_a_changed_document_is_read_again(tmp_path: Path) -> None:
    workspace = documented(tmp_path)
    first = Workspace.open(workspace)
    target = folder_of(workspace) / "rag.shared.docs.json"
    assert target.is_file()
    assert Workspace.open(workspace).docs == first.docs
    target.write_text(re.sub(r'(\["README\.md", )(\d+)', r'\1"\2"', target.read_text()))  # a line as a string
    assert Workspace.open(workspace).docs == first.docs
    write(workspace / "shared", {"README.md": "# Shared\n\n`make_order` makes one.\n"})
    again = Workspace.open(workspace, previous=first)
    assert again is not first
    assert Citation("README.md", 3, "src/shared/models.py::make_order") in again.docs["shared"]
    assert Workspace.open(workspace, use_cache=False).docs["shared"] == again.docs["shared"]


def test_a_document_edited_alone_keeps_the_graph_and_the_links(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The simplify pass over 0.4.0: the label hashed the documents, so a README edited rebuilt the repository's graph,
    words, fingerprints and links (an MCP re-open, 0.12 s then 0.70 s). A document has a label of its own: its links to
    the code are read again, and nothing else."""
    workspace = documented(tmp_path)
    first = Workspace.open(workspace)
    write(workspace / "shared", {"README.md": "# Shared\n\n`make_order` makes one.\n"})
    monkeypatch.setattr(workspace_module, "build", lambda *_args, **_kwargs: pytest.fail("a graph built again"))
    monkeypatch.setattr(link, "consumer_links", lambda *_args: pytest.fail("the links built again"))
    for again in (Workspace.open(workspace), Workspace.open(workspace, previous=first)):
        assert again.repos == first.repos and again.graphs == first.graphs and again.links == first.links
        assert Citation("README.md", 3, "src/shared/models.py::make_order") in again.docs["shared"]
    assert Workspace.open(workspace, previous=first).graphs["shared"] is first.graphs["shared"]


def test_documents_are_rendered_apart_after_the_tests_and_counted() -> None:
    tests, docs = ("lib/tests/test_a.py",), ("lib/README.md:3",)
    lib = RepoImpact("lib", "changed", "the change is made here", (), tests, (), docs)
    text = render.impact(Impact(("lib/pkg/push.py",), (lib,), ()))
    assert "lib: changed (the change is made here); 0 file(s), 1 test(s), 1 document(s) naming it" in text
    assert text.endswith(
        f"\n\n{render.TESTS_TO_RUN}:\n  lib:\n    lib/tests/test_a.py\n\n"
        "lib:\n  documents that name a changed definition or file (check them):\n    lib/README.md:3"
    )


def test_the_command_line_and_the_mcp_server_carry_the_documents(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = documented(tmp_path)
    assert main(["-C", str(workspace), "impact", "shared", "src/shared/models.py"]) == 0
    assert "    shared/docs/make.md:1" in capsys.readouterr().out
    assert main(["-C", str(workspace), "--json", "impact", "shared", "src/shared/models.py"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert {one["repo"]: one["docs"] for one in answer["repos"]}["shared"][-1] == "shared/docs/make.md:1"
    server = pytest.importorskip("codegraph_rag.mcp_server").build_server(workspace)

    async def asked() -> str:
        found = await server.call_tool("impact", {"repo": "shared", "paths": ["src/shared/models.py"]})
        return "\n".join(getattr(block, "text", "") for block in getattr(found, "content", ()))

    assert "    shared/docs/make.md:1" in asyncio.run(asked())
