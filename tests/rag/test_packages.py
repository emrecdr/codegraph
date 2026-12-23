"""What a repository exports: by its build configuration, else by its layout, never its tests (the review of the
plan: a dependency's tests in a graph of two repositories answered the consumer's own imports)."""

from __future__ import annotations

from codegraph_rag.packages import exported

FILES = ["src/shop/__init__.py", "src/shop/core.py", "src/shop/tests/test_core.py", "tests/test_x.py", "tool.py"]
#: A TOML text nested deeper than Python's reader goes, on which `tomllib` raises RecursionError.
NESTED = "x = " + "[" * 2000 + "]" * 2000 + "\n"


def test_hatch_s_packages_name_the_roots_and_a_package_s_own_tests_are_left_out() -> None:
    held = exported('[tool.hatch.build.targets.wheel]\npackages = ["src/shop"]\n', FILES)
    assert held.packages == ("shop",)
    assert held.library == ("src/shop/__init__.py", "src/shop/core.py")


def test_setuptools_packages_under_package_dir_and_its_modules() -> None:
    config = '[tool.setuptools]\npackages = ["shop", "shop.sub"]\npy-modules = ["tool"]\n'
    config += '[tool.setuptools.package-dir]\n"" = "src"\n'
    held = exported(config, [*FILES, "src/tool.py"])
    assert held.packages == ("shop", "tool")
    assert "src/tool.py" in held.library


def test_poetry_s_include_from() -> None:
    held = exported('[tool.poetry]\npackages = [{include = "shop", from = "src"}]\n', FILES)
    assert held.packages == ("shop",)


def test_uv_s_own_backend_takes_the_project_s_name_under_src() -> None:
    config = '[project]\nname = "shop"\n[build-system]\nbuild-backend = "uv_build"\n'
    assert exported(config, FILES).packages == ("shop",)


def test_the_layout_takes_a_namespace_package_under_src() -> None:
    held = exported(None, ["src/acme/tools/run.py", "src/tests/test_run.py", "docs/conf.py"])
    assert held.packages == ("acme",)
    assert held.library == ("src/acme/tools/run.py",)


def test_the_layout_takes_top_level_packages_but_never_tests_docs_or_scripts() -> None:
    files = ["shop/__init__.py", "shop/a.py", "tests/__init__.py", "docs/__init__.py", "scripts/__init__.py"]
    assert exported("", files).packages == ("shop",)


def test_a_single_module_named_as_the_distribution() -> None:
    assert exported('[project]\nname = "my-tool"\n', ["my_tool.py", "setup.py"]).packages == ("my_tool",)


def test_the_manifest_names_the_roots_itself_and_a_broken_pyproject_falls_back_to_the_layout() -> None:
    assert exported("[broken", FILES, ["tool.py"]).packages == ("tool",)
    assert exported("[broken", FILES).packages == ("shop",)


def test_a_pyproject_nested_too_deep_to_read_falls_back_to_the_layout() -> None:
    """The read-only audit of 2026-12-23: `tomllib` raised RecursionError on a deep nest of arrays, which no reader
    caught, so one repository's pyproject.toml stopped every tool, the reason hidden, and the command line printed a
    traceback. It reads as one that does not parse, as codegraph's own configuration reader reads it."""
    assert exported(NESTED, FILES).packages == ("shop",)


def test_a_build_table_of_the_wrong_shape_is_read_as_the_layout() -> None:
    """The code review of 0.3.0: a table of the wrong shape raised AttributeError."""
    assert exported('[tool]\nhatch = "x"\n', FILES).packages == ("shop",)
    assert exported("[tool.hatch.build]\ntargets = 1\n", FILES).packages == ("shop",)


def test_a_setuptools_package_of_the_wrong_shape_is_left_out() -> None:
    """The code review of 0.3.0, round 3: `packages = [{...}]` raised AttributeError, and the workspace with it."""
    config = '[tool.setuptools]\npackages = [{include = "x"}, "shop"]\n[tool.setuptools.package-dir]\n"" = "src"\n'
    assert exported(config, FILES).packages == ("shop",)


def test_uv_s_backend_exports_a_namespace_module_by_its_top_name() -> None:
    """The code review of 0.3.0, round 3: `module-name = "ns.pkg"` exported nothing."""
    config = '[project]\nname = "x"\n[build-system]\nbuild-backend = "uv_build"\n[tool.uv.build-backend]\n'
    held = exported(config + 'module-name = "ns.pkg"\n', ["src/ns/pkg/__init__.py", "src/ns/pkg/m.py"])
    assert (held.packages, held.library) == (("ns",), ("src/ns/pkg/__init__.py", "src/ns/pkg/m.py"))
    assert exported(config + 'module-name = ["a", "b"]\n', ["src/a/x.py", "src/b/y.py"]).packages == ("a", "b")


def test_a_root_the_manifest_names_with_a_slash_is_the_folder() -> None:
    """An outside review of 0.3.0 (F5): `packages = ["src/shop/"]` exported nothing."""
    assert exported(None, FILES, ["src/shop/"]).packages == ("shop",)
    assert exported('[tool.poetry]\npackages = [{include = "shop", from = 123}]\n', FILES).packages == ("shop",)
