"""The MCP server, where its optional extra is installed: its read-only tools over the workspace it was started for,
each answering in text, and a repository not in the workspace a tool error, never a crash."""

from __future__ import annotations

import asyncio
import re
import threading
import time
from pathlib import Path

import pytest
from rag_helpers import SHARED, editable, repo, text_of, write

pytest.importorskip("mcp")

from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult, InputRequiredResult

from codegraph_rag import cli, discover, mcp_server, query
from codegraph_rag.mcp_server import build_server


def test_the_read_only_tools_answer_over_the_workspace(tmp_path: Path) -> None:
    server = build_server(editable(tmp_path))

    async def asked() -> tuple[list[str], str, str, str]:
        tools = await server.list_tools()
        found = await server.call_tool("find_code", {"question": "customer order total"})
        reached = await server.call_tool("impact", {"repo": "shared", "paths": ["src/shared/models.py"]})
        joined = await server.call_tool("connections", {"id": "shared/src/shared/models.py::Order"})
        return sorted(tool.name for tool in tools), text_of(found), text_of(reached), text_of(joined)

    names, found, reached, joined = asyncio.run(asked())
    assert names == [
        "callees",
        "callers",
        "code_context",
        "connections",
        "dependents",
        "duplicate_groups",
        "duplicates",
        "find_code",
        "impact",
        "impact_of_diff",
        "import_path",
        "pin_bump",
        "similar_code",
        "workspace",
    ]
    assert found.startswith("1. shared/src/shared/models.py - Order")
    assert "service: now" in reached
    assert "subclasses: 1 (1 across repositories)" in joined


def test_a_repository_not_in_the_workspace_is_a_tool_error(tmp_path: Path) -> None:
    repo(tmp_path, "only", {"a.py": ""})
    server = build_server(tmp_path)

    async def asked() -> None:
        await server.call_tool("dependents", {"repo": "elsewhere"})

    with pytest.raises(Exception, match="no repository 'elsewhere'"):
        asyncio.run(asked())


def test_a_question_asked_wrongly_is_a_tool_error_saying_why(tmp_path: Path) -> None:
    """An outside review of 0.3.0 (F3): `import_path` with a file not there, and any tool over a manifest that does not
    parse, raised an error that hid the message."""
    repo(tmp_path, "only", {"a.py": ""})
    server = build_server(tmp_path)

    async def asked(tool: str, arguments: dict[str, object]) -> None:
        await server.call_tool(tool, arguments)

    with pytest.raises(Exception, match=r"no file 'only/bad\.py'"):
        asyncio.run(asked("import_path", {"source": "only/bad.py", "target": "only/a.py"}))
    (tmp_path / "codegraph-workspace.toml").write_text("[broken\n")
    with pytest.raises(Exception, match="does not parse"):
        asyncio.run(asked("find_code", {"question": "a"}))
    # the principal audit of 2026-12-15, validated: a manifest not UTF-8 said no file, one unreadable nothing at all
    (tmp_path / "codegraph-workspace.toml").write_bytes(b"\xff")
    with pytest.raises(Exception, match=r"codegraph-workspace\.toml could not be read: not UTF-8"):
        asyncio.run(asked("workspace", {}))
    # the read-only audit of 2026-12-23: a deep nest of arrays raised RecursionError, the reason hidden
    (tmp_path / "codegraph-workspace.toml").write_text("x = " + "[" * 2000 + "]" * 2000 + "\n")
    with pytest.raises(Exception, match=r"codegraph-workspace\.toml does not parse: nested too deep"):
        asyncio.run(asked("workspace", {}))


def test_a_root_that_is_itself_a_repository_stops_the_server_saying_so(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The read-only audit of 2026-12-23: started with `--root <repo>` (pyproject.toml's comment showed `--root .`),
    the server read no repository and answered each search "Nothing found. Try the names...". It now refuses to start,
    saying why on stderr, where a client shows a server's failure; a folder of no repository at all still starts."""
    one = repo(tmp_path, "one", {"a.py": ""})
    with pytest.raises(SystemExit) as refused:
        mcp_server.main(["--root", str(one)])
    assert refused.value.code == cli.USAGE
    whole = f"{one.resolve()} is itself a git repository: give the folder that holds your repositories (its parent)"
    assert whole in capsys.readouterr().err
    held = build_server(one.resolve())  # started otherwise, each tool says it (the simplify pass of 0.5.4)
    with pytest.raises(Exception, match=re.escape(whole)):
        asyncio.run(held.call_tool("find_code", {"question": "order"}))
    # review round 2 of 0.5.4: a folder left out below it took the refusal away, the server started on it
    (one / "broken").mkdir()
    (one / "broken" / ".git").write_text("nonsense\n")
    with pytest.raises(SystemExit) as refused:
        mcp_server.main(["--root", str(one)])
    assert refused.value.code == cli.USAGE
    assert f"{whole}; left out below it:\n- skipped: broken: " in capsys.readouterr().err
    (tmp_path / "nothing").mkdir()
    server = build_server(tmp_path / "nothing")

    async def asked() -> list[str]:
        return [text_of(await server.call_tool(name, {"question": "order"})) for name in ("find_code", "code_context")]

    for found in asyncio.run(asked()):
        assert found.startswith("Nothing found: no repository was read") and "Try the names" not in found


def test_a_name_that_is_no_utf_8_is_said_escaped_and_the_answer_is_written_whole(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Probed for 0.4.1 over stdio, with the `mcp` library's client: git lists a name that is not UTF-8 (Linux holds
    one) decoded with a lone surrogate, and listed unread it reached an answer, which the stdio writer could not write
    (pydantic: "surrogates not allowed"). The call timed out and the server stopped, every later call refused. The
    name is built here, as macOS and Windows hold none on disk; its answer is written as the stdio writer writes it."""
    repo(tmp_path, "lat", {"ok.py": "x = 1\n"})
    listing = discover.git

    def git(root: Path, *args: str, errors: str = "replace") -> str | None:
        out = listing(root, *args, errors=errors)
        held = out is not None and args[:1] == ("ls-files",) and "--cached" in args
        return f"{out}caf\udce9.py\0" if held else out

    monkeypatch.setattr(discover, "git", git)
    server = build_server(tmp_path)

    async def asked() -> CallToolResult | InputRequiredResult:
        return await server.call_tool("connections", {"id": "lat"})

    answer = asyncio.run(asked())
    said = "lat: 1 file(s) whose name an answer cannot print as it is, never read, e.g. caf\\udce9.py"
    assert said in text_of(answer)
    assert "\\udce9" in answer.model_dump_json()  # as the stdio writer writes it: pydantic refused a lone surrogate


def test_impact_takes_at_least_one_path_and_names_the_file_a_loose_one_may_be(tmp_path: Path) -> None:
    """A change to no file answered "A change to :", reaching nothing; a path given without its folders was refused
    naming none of the files it may be."""
    server = build_server(editable(tmp_path))

    async def schema() -> dict:
        return {tool.name: tool.input_schema["properties"] for tool in await server.list_tools()}["impact"]

    async def asked(paths: list[str]) -> None:
        await server.call_tool("impact", {"repo": "shared", "paths": paths})

    assert asyncio.run(schema())["paths"]["minItems"] == 1
    with pytest.raises(Exception, match="at least 1 item"):
        asyncio.run(asked([]))
    with pytest.raises(Exception, match=r"did you mean: src/shared/models\.py"):
        asyncio.run(asked(["models.py"]))


def test_the_two_search_tools_rank_tests_as_code_when_asked(tmp_path: Path) -> None:
    """As the command line's `--tests` does: an outside audit of 0.3.2 found the MCP tools could not."""
    server = build_server(editable(tmp_path))

    async def asked() -> tuple[dict, str]:
        tools = {tool.name: tool.input_schema["properties"] for tool in await server.list_tools()}
        found = await server.call_tool("find_code", {"question": "test models order", "tests": True})
        return tools, text_of(found)

    tools, found = asyncio.run(asked())
    assert "tests" in tools["find_code"] and "tests" in tools["code_context"]
    assert found.startswith("1. shared/src/shared/tests/test_inside.py")  # fourth without the flag


def test_every_tool_s_answer_is_bounded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The review of 0.3.1, round 1: `import_path` alone was not cut at the limit."""
    from codegraph_rag import render

    server = build_server(editable(tmp_path))
    monkeypatch.setattr(render, "path", lambda *_: "x\n" * 20_000)

    async def asked() -> str:
        found = await server.call_tool(
            "import_path", {"source": "service/service/api.py", "target": "service/service/api.py"}
        )
        return text_of(found)

    assert len(asyncio.run(asked())) <= render.LIMIT


def test_who_calls_a_definition_is_one_tool_and_each_answer_says_what_it_is_at_least_of(tmp_path: Path) -> None:
    """The owner's three questions, each one call: who calls it (`callers`, direct or on, tests in or out), what it
    calls (`connections`' calls), what a change to it affects (`impact` with `symbols`)."""
    root = editable(tmp_path)
    (root / "service" / "service" / "report.py").write_text(
        "from shared import Order\n\n\ndef page():\n    return Order().total()\n"
    )
    server = build_server(root)
    total = "shared/src/shared/models.py::Order.total"

    async def asked() -> tuple[dict, str, str]:
        tools = {tool.name: tool for tool in await server.list_tools()}
        found = await server.call_tool("callers", {"id": total, "transitive": True, "tests": True})
        changed = await server.call_tool(
            "impact",
            {"repo": "shared", "paths": ["src/shared/models.py"], "symbols": ["src/shared/models.py::Order.total"]},
        )
        return tools, text_of(found), text_of(changed)

    tools, found, changed = asyncio.run(asked())
    assert set(tools["callers"].input_schema["properties"]) == {
        "id",
        "transitive",
        "tests",
        "max_depth",
        "limit",
        "offset",
        "detailed",
    }
    assert found.startswith(f"Who calls {total}, a definition (and who calls them, tests in): 1 caller(s)")
    assert "by definition: 1 definition(s)" in changed
    for name in ("callers", "connections", "impact"):
        assert "at least" in (tools[name].description or "").lower(), name


#: A burst of first calls, as Claude Code sends read-only tools in parallel (the audit of 0.4.0's six).
BURST = [
    ("workspace", {}),
    ("dependents", {"repo": "shared"}),
    ("impact", {"repo": "shared", "paths": ["src/shared/models.py"]}),
    ("connections", {"id": "shared/src/shared/models.py::Order"}),
    ("callers", {"id": "shared/src/shared/models.py::Order.total", "tests": True}),
    ("find_code", {"question": "customer order total"}),
]


def asked_at_once(server: MCPServer, calls: list[tuple[str, dict]]) -> list[str]:
    """Each call's text, the calls sent together, each on a worker thread of its own as the SDK runs a tool."""

    async def asked() -> list[str]:
        return [text_of(one) for one in await asyncio.gather(*(server.call_tool(n, a) for n, a in calls))]

    return asyncio.run(asked())


def asked_in_turn(server: MCPServer, calls: list[tuple[str, dict]]) -> list[str]:
    async def asked() -> list[str]:
        return [text_of(await server.call_tool(n, a)) for n, a in calls]

    return asyncio.run(asked())


def test_calls_at_once_open_the_workspace_once_and_once_more_after_an_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The audit of 0.4.0: six first calls at once each opened the workspace (16.2 s and 1.7 GB on twelve repositories,
    against 7.0 s and 0.83 GB one after another), and after a one-file edit each built the edited repository again.
    The answers are those of the same calls one after another."""
    from codegraph_rag import workspace as opening

    root = editable(tmp_path)
    built: list[int] = []
    real = opening._built

    def slow(*args: object, **kwargs: object) -> object:
        built.append(1)
        time.sleep(0.2)  # every call comes while the first builds
        return real(*args, **kwargs)

    monkeypatch.setattr(opening, "_built", slow)
    at_once, in_turn = build_server(root), build_server(root)  # two servers over the same repositories
    assert asked_at_once(at_once, BURST) == asked_in_turn(in_turn, BURST)
    assert len(built) == 1 + 1  # one open at once, one in turn
    edit = {"src/shared/models.py": SHARED["src/shared/models.py"] + "\n    def discount(self):\n        return 1\n"}
    write(root / "shared", edit)
    assert asked_at_once(at_once, BURST) == asked_in_turn(in_turn, BURST)
    assert len(built) == 2 + 2


def test_questions_on_an_open_workspace_are_answered_at_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One open at a time, never one question at a time: two questions meet inside the query, which they could not
    if one waited for the other."""
    from codegraph_rag import query

    server = build_server(editable(tmp_path))
    meet = threading.Barrier(2, timeout=5)
    real = query.dependents

    def met(*args: object, **kwargs: object) -> object:
        meet.wait()
        return real(*args, **kwargs)

    monkeypatch.setattr(query, "dependents", met)
    found = asked_at_once(server, [("dependents", {"repo": "shared"})] * 2)
    assert found[0] == found[1]
    assert found[0].startswith("1 repositories depend on shared")


def test_every_tool_answers_in_text_alone(tmp_path: Path) -> None:
    """The audit of 0.4.0: each tool returns `str`, so the SDK published `outputSchema {result: string}` and sent the
    text again as `structuredContent`, doubling every answer."""
    server = build_server(editable(tmp_path))

    async def asked() -> tuple[list, object]:
        return await server.list_tools(), await server.call_tool("workspace", {})

    tools, answer = asyncio.run(asked())
    assert [tool.name for tool in tools if tool.output_schema is not None] == []
    assert getattr(answer, "structured_content", None) is None
    assert text_of(answer).startswith("2 repositories in")


def test_the_groups_connections_takes_are_an_enum_of_query_s_names(tmp_path: Path) -> None:
    """The principal audit of 2026-12-15, validated: the schema said `{"items": {"type": "string"}}`, the names in the
    description alone, so an agent learned them only from the error a wrong one gave. The enum is `query.GROUP_NAMES`,
    the one place the names are kept, which the command's `--group` takes as its choices too."""
    server = build_server(editable(tmp_path))

    async def asked() -> list:
        return await server.list_tools()

    (tool,) = [one for one in asyncio.run(asked()) if one.name == "connections"]
    items = tool.input_schema["properties"]["groups"]["anyOf"][0]["items"]
    assert items == {"enum": list(query.GROUP_NAMES), "type": "string"}
    wrong = server.call_tool("connections", {"id": "shared", "groups": ["nope"]})
    with pytest.raises(Exception, match="no group 'nope': the groups are imports, imported by"):
        asyncio.run(wrong)
    with pytest.raises(SystemExit) as refused:
        cli._parser().parse_args(["connections", "shared", "--group", "nope"])
    assert refused.value.code == cli.USAGE


#: The most characters of a server's instructions Claude Code keeps (the read-only audit of 2026-12-23).
INSTRUCTIONS_MOST = 4_096


def test_the_server_says_when_to_use_it_in_the_words_agents_search_by(tmp_path: Path) -> None:
    """The read-only audit of 2026-12-23: the instructions and the tools' descriptions never said "reference", "usage",
    "affected", "breaking" or "before", the words an agent looks for its tools by, nor when to use them or how they
    differ from a language server; the impact tool held a measured share, which goes stale; and three texts counted the
    tools ("thirteen"), which the owner's rule forbids."""
    said = mcp_server.INSTRUCTIONS
    assert len(said) < INSTRUCTIONS_MOST
    for word in ("reference", "usage", "affected", "breaking", "before", "language server", "find_code"):
        assert word in said.lower(), word
    when = said.partition("When to use it:")[2].partition("The tools:")[0]
    assert "pin_bump" in when and "before bumping a pin" in when.lower()  # bump-check's tool, when to use it too
    server = build_server(editable(tmp_path))

    async def asked() -> dict[str, str]:
        return {tool.name: tool.description or "" for tool in await server.list_tools()}

    described = asyncio.run(asked())
    for name, words in (
        ("callers", ("references", "usages")),
        ("callees", ("usages",)),
        ("impact", ("affected",)),
        ("connections", ("references", "usages")),
    ):
        lead = described[name].lower().partition(":")[0]
        assert all(word in lead for word in words), (name, lead)
    assert "0.09" not in described["impact"] and "replayed" not in described["impact"]
    # review round 2 of 0.5.4: it named the files not parsed alone, though the answer is at least of three (README)
    bump = described["pin_bump"].partition("At least:")[2]
    for said in ("not parsed", "never read for their names", "at the pin and now", "read as outside"):
        assert said in bump, said
    root = Path(__file__).parents[2]
    for text in (mcp_server.__doc__ or "", (root / "README.md").read_text(encoding="utf-8")):
        assert "thirteen" not in text.lower()
