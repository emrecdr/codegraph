"""A consumer's pins on the workspace's repositories: the lock first, as an install takes it, then
`[tool.uv.sources]`, then a direct URL, else a version from an index."""

from __future__ import annotations

from codegraph_rag.manifest import LOCKED, Requirement, dist_name, normalized, pinned, pins, requirements
from codegraph_rag.model import Pin

DISTS = {"shared-lib": "shared", "service": "service"}
SHA = "5210f12ccb5c47e1a2975dd969a64960e0abc04a"


def test_names_compare_as_pep_503_says() -> None:
    assert normalized("Shared_Lib") == normalized("shared.lib") == "shared-lib"
    assert dist_name('[project]\nname = "Shared_Lib"\n') == "shared-lib"


def test_a_direct_git_url_pins_its_rev_and_a_group_is_said() -> None:
    config = f'[project]\nname = "service"\ndependencies = ["shared_lib @ git+https://host/shared@{SHA}"]\n'
    config += '[dependency-groups]\ndev = ["Shared-Lib>=1", {include-group = "other"}]\n'
    assert pins("service", config, None, DISTS) == (
        Pin("service", "shared", "git", SHA, ""),
        Pin("service", "shared", "index", "", "group:dev"),
    )


def test_the_lock_s_resolved_commit_wins_over_the_requirement() -> None:
    config = '[project]\nname = "service"\ndependencies = ["shared-lib @ git+https://host/shared@main"]\n'
    lock = (
        f'[[package]]\nname = "shared-lib"\nversion = "1"\nsource = {{ git = "https://host/shared?rev=main#{SHA}" }}\n'
    )
    assert pins("service", config, lock, DISTS) == (Pin("service", "shared", "git", SHA, ""),)


def test_an_editable_source_and_an_index_version_from_the_lock() -> None:
    config = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n'
    config += '[tool.uv.sources]\nshared-lib = {path = "../shared", editable = true}\n'
    assert pins("service", config, None, DISTS) == (Pin("service", "shared", "editable", "../shared", ""),)
    lock = '[[package]]\nname = "shared-lib"\nversion = "1.4.2"\nsource = { registry = "https://pypi.org/simple" }\n'
    assert pins("service", config, lock, DISTS) == (Pin("service", "shared", "index", "1.4.2", ""),)


def test_a_workspace_member_and_an_extra() -> None:
    config = '[project]\nname = "service"\n[project.optional-dependencies]\nall = ["shared-lib"]\n'
    config += "[tool.uv.sources]\nshared-lib = { workspace = true }\n"
    assert pins("service", config, None, DISTS) == (Pin("service", "shared", "workspace", "", "extra:all"),)


def test_no_pin_on_itself_or_on_a_distribution_no_repository_holds() -> None:
    config = '[project]\nname = "service"\ndependencies = ["service[extra]", "requests>=2"]\n'
    assert pins("service", config, None, DISTS) == ()
    assert pins("service", "[not toml", "[not toml", DISTS) == ()


def test_tables_of_the_wrong_shape_are_read_as_none_never_a_crash() -> None:
    """The code review of 0.3.0: one repository's pyproject of the wrong shape stopped the whole workspace."""
    assert pins("service", '[project]\nname = "service"\noptional-dependencies = ["x"]\n', None, DISTS) == ()
    assert pins("service", 'project = "service"\n', None, DISTS) == ()
    config = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n[tool.uv]\nsources = ["x"]\n'
    assert pins("service", config, None, DISTS) == (Pin("service", "shared", "index", "", ""),)


def test_sources_given_by_marker_say_the_pin_is_not_known() -> None:
    """The code review of 0.3.0: uv's list of sources, one by marker, read as a version from an index."""
    config = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n[tool.uv.sources]\n'
    config += 'shared-lib = [{ path = "../shared", marker = "sys_platform == \'linux\'" }, { git = "https://x" }]\n'
    assert pins("service", config, None, DISTS) == (Pin("service", "shared", "url", "several sources, by marker", ""),)


def test_a_lock_of_the_wrong_shape_is_read_as_none() -> None:
    """The code review of 0.3.0, round 2: a lock's package that is no table raised AttributeError."""
    config = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n'
    assert pins("service", config, "package = [1]\n", DISTS) == (Pin("service", "shared", "index", "", ""),)


def test_a_pyproject_or_a_lock_nested_too_deep_to_read_is_read_as_none() -> None:
    """The read-only audit of 2026-12-23: `tomllib` raised RecursionError on a deep nest of arrays, which no reader
    caught, so one repository's uv.lock or pyproject.toml stopped every tool, the reason hidden. Each reads as one that
    does not parse."""
    nested = "x = " + "[" * 2000 + "]" * 2000 + "\n"
    config = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n'
    assert pins("service", config, nested, DISTS) == (Pin("service", "shared", "index", "", ""),)
    assert pins("service", nested, None, DISTS) == () and dist_name(nested) == ""


def test_a_repository_the_lock_alone_pins_is_a_pin_through_the_lock() -> None:
    """The code review of 0.3.0, round 2: what a consumer installs of a repository it takes through another is in its
    own lock, which says when a change reaches it."""
    config = '[project]\nname = "top"\ndependencies = ["mid"]\n'
    lock = f'[[package]]\nname = "shared-lib"\nversion = "1"\nsource = {{ git = "https://x/s?rev=main#{SHA}" }}\n'
    dists = {"shared-lib": "shared", "mid": "mid", "top": "top"}
    assert pins("top", config, lock, dists) == (
        Pin("top", "mid", "index", "", ""),
        Pin("top", "shared", "git", SHA, "lock"),
    )


def test_a_lock_rev_followed_by_other_parameters_is_the_rev_alone() -> None:
    """An outside review of 0.3.0 (F7): `?rev=abc&subdirectory=x` with no `#` took the parameters into the rev."""
    config = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n'
    lock = '[[package]]\nname = "shared-lib"\nversion = "1"\n'
    lock += 'source = { git = "https://x/s?rev=abc123&subdirectory=pkg" }\n'
    assert pins("service", config, lock, DISTS) == (Pin("service", "shared", "git", "abc123", ""),)


def test_a_lock_url_with_a_malformed_host_never_stops_the_workspace() -> None:
    """The review of 0.3.1, round 1: `urlsplit` raised ValueError on a malformed host, and the workspace stopped; its
    `rev` is read all the same."""
    config = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n'
    lock = '[[package]]\nname = "shared-lib"\nversion = "1"\nsource = { git = "https://[notip]/s?rev=x" }\n'
    assert pins("service", config, lock, DISTS) == (Pin("service", "shared", "git", "x", ""),)


def test_a_lock_rev_keeps_its_plus() -> None:
    """The review of 0.3.1, round 1: `rev=v1.0+build` came out `v1.0 build`, which git cannot be asked of."""
    config = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n'
    lock = '[[package]]\nname = "shared-lib"\nversion = "1"\nsource = { git = "https://x/s?rev=v1.0+build" }\n'
    assert pins("service", config, lock, DISTS) == (Pin("service", "shared", "git", "v1.0+build", ""),)


def test_a_requirement_by_a_name_no_repository_has_now_is_kept_where_git_pins_it() -> None:
    """A git pin may name a repository by a name it had (an outside report on 0.4.1: codegraph became `codegraph-ast`),
    which the workspace asks git of (`workspace._former`): such a requirement is kept, declared or held by the lock
    alone, the lock's commit first; one from an index, held by the lock alone, can name none."""
    other = "0" * 40
    config = f'[project]\nname = "top"\ndependencies = ["old-lib @ git+https://x/old@{SHA}", "requests>=2"]\n'
    lock = (
        f'[[package]]\nname = "old-lib"\nversion = "1"\nsource = {{ git = "https://x/old?rev=main#{other}" }}\n'
        f'[[package]]\nname = "older-lib"\nversion = "1"\nsource = {{ git = "https://x/older#{SHA}" }}\n'
        '[[package]]\nname = "idna"\nversion = "3"\nsource = { registry = "https://pypi.org/simple" }\n'
    )
    found = requirements(config, lock, {"top", "shared-lib"})
    assert found == (
        Requirement("old-lib", "", "git", other),
        Requirement("older-lib", LOCKED, "git", SHA),
        Requirement("requests", "", "index", ""),
    )
    assert pinned("top", found, {"old-lib": "shared", "older-lib": "mid", "top": "top"}) == (
        Pin("top", "mid", "git", SHA, LOCKED),
        Pin("top", "shared", "git", other, ""),
    )
    assert pinned("top", found, {"older-lib": "mid"}) == ()  # one the lock alone holds: only beside one declared
    assert requirements('[project]\nname = "top"\ndependencies = ["requests"]\n', lock, {"top"}) == ()


def test_a_control_character_in_a_pin_or_a_distribution_s_name_is_kept_escaped() -> None:
    """An outside report on 0.4.1: a TOML string may hold any character, and a pin's rev or folder, its group and a
    distribution's name reach the answers' text (`repos`, `dependents`, `connections`, `impact`): kept raw, a newline
    forged a line, an escape character reached a terminal."""
    config = '[project]\nname = "service"\ndependencies = ["shared-lib"]\n'
    config += '[project.optional-dependencies]\n"x\\u001b[2J" = ["shared-lib"]\n'
    config += '[tool.uv.sources]\nshared-lib = { git = "https://host/shared", rev = "main\\n- forged" }\n'
    assert pins("service", config, None, DISTS) == (
        Pin("service", "shared", "git", "main\\n- forged", ""),
        Pin("service", "shared", "git", "main\\n- forged", "extra:x\\x1b[2J"),
    )
    lock = '[[package]]\nname = "shared-lib"\nversion = "1"\nsource = { editable = "../sha\\u0085red" }\n'
    assert pins("service", '[project]\nname = "service"\ndependencies = ["shared-lib"]\n', lock, DISTS) == (
        Pin("service", "shared", "editable", "../sha\\x85red", ""),
    )
    assert dist_name('[project]\nname = "Evil\\u001b[31m"\n') == "evil\\x1b[31m"


def test_a_control_character_in_what_the_lock_alone_holds_is_kept_escaped() -> None:
    """The rebase onto the pin found by its commit: a requirement the lock alone holds, pinned by git, is kept whatever
    its name, and `workspace._former` prints its name and revs in a `duplicate` finding; read raw from uv.lock, a
    newline in either forged a line of it. Its name is escaped as `dist_name` escapes one, so the two still compare."""
    config = '[project]\nname = "top"\ndependencies = ["shared-lib"]\n'
    lock = '[[package]]\nname = "Old\\u001b[2Jlib"\nversion = "1"\nsource = { git = "https://x/old#main\\n- forged" }\n'
    assert requirements(config, lock, {"shared-lib"}) == (
        Requirement("old\\x1b[2jlib", LOCKED, "git", "main\\n- forged"),
        Requirement("shared-lib", "", "index", ""),
    )
    assert dist_name('[project]\nname = "Old\\u001b[2Jlib"\n') == "old\\x1b[2jlib"
