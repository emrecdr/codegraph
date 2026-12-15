"""The links that cross repositories, by codegraph's own resolution over a consumer and its dependencies' library
files: each rule from the review of the plan (2026-12-08) as a case."""

from __future__ import annotations

from codegraph import Use, build
from codegraph_rag.link import crossing, dependencies
from codegraph_rag.model import Finding, Link, Pin, Repo
from codegraph_rag.packages import exported


def crossed(
    repos: dict[str, dict[str, str]], pins: list[Pin], unread: dict[str, dict[str, str]] | None = None
) -> tuple[tuple[Link, ...], tuple[Use, ...], tuple[Finding, ...]]:
    held = {}
    for name, files in repos.items():
        found = exported(files.get("pyproject.toml"), files)
        held[name] = Repo(name, f"/w/{name}", "c", "", found.packages, found.library)
    texts = {
        name: {path: text for path, text in files.items() if path.endswith(".py")} for name, files in repos.items()
    }
    graphs = {name: build(text, commit="c", unread=(unread or {}).get(name)) for name, text in texts.items()}
    return crossing(held, graphs, texts, unread or {}, pins)


def linked(
    repos: dict[str, dict[str, str]], pins: list[Pin], unread: dict[str, dict[str, str]] | None = None
) -> tuple[tuple[Link, ...], tuple[Finding, ...]]:
    links, _uses, findings = crossed(repos, pins, unread)
    return links, findings


SHARED = {
    "src/shared/__init__.py": "from .models import Order\n",
    "src/shared/models.py": "class Order:\n    pass\n",
    "src/shared/tests/test_models.py": "",
    "tests/conftest.py": "",
}
ON_SHARED = [Pin("app", "shared", "path", "../shared")]


def test_an_import_reaches_another_repository_s_definition_through_its_re_export() -> None:
    links, findings = linked({"shared": SHARED, "app": {"app/run.py": "from shared import Order\n"}}, ON_SHARED)
    assert links == (
        Link("imports", "app/app/run.py", 1, "shared/src/shared/__init__.py", "shared/src/shared/models.py::Order"),
    )
    assert findings == ()


def test_a_re_export_of_a_third_repository_is_followed_only_with_it_in_the_closure() -> None:
    mid = {"src/mid/__init__.py": "from core.base import Base\n"}
    core = {"src/core/__init__.py": "", "src/core/base.py": "class Base:\n    pass\n"}
    app = {"app/run.py": "from mid import Base\n\n\nclass Mine(Base):\n    pass\n"}
    pins = [Pin("app", "mid", "path"), Pin("mid", "core", "path")]
    links, _ = linked({"core": core, "mid": mid, "app": app}, pins)
    assert Link("imports", "app/app/run.py", 1, "mid/src/mid/__init__.py", "core/src/core/base.py::Base") in links
    assert Link("inherits", "app/app/run.py::Mine", 4, "core/src/core/base.py::Base") in links
    assert dependencies(pins) == {"app": {"mid", "core"}, "mid": {"core"}}


def test_two_repositories_that_export_one_package_stay_ambiguous() -> None:
    twin = {"src/shared/__init__.py": "", "src/shared/models.py": ""}
    app = {"app/run.py": "import shared.models\n"}
    links, _ = linked({"one": twin, "two": twin, "app": app}, [Pin("app", "one", "path"), Pin("app", "two", "path")])
    assert links == (
        Link("imports", "app/app/run.py", 1, "", "", ("one/src/shared/models.py", "two/src/shared/models.py")),
    )


def test_the_consumer_s_own_answer_stands_and_a_dependency_s_tests_are_never_in_reach() -> None:
    app = {"app/run.py": "from conftest import x\nfrom shared.tests import test_models\nimport utils\n", "utils.py": ""}
    links, findings = linked({"shared": {**SHARED, "src/utils.py": ""}, "app": app}, ON_SHARED)
    assert links == ()
    assert findings == (
        Finding("unresolved", "app/app/run.py", 2, "imports shared.tests.test_models, which reaches no file"),
    )


def test_an_undeclared_import_is_a_finding_and_never_a_link() -> None:
    app = {"app/run.py": "from shared import Order\nimport shared.models\n"}
    links, findings = linked({"shared": SHARED, "app": app}, [])
    assert links == ()
    assert findings == (
        Finding(
            "undeclared",
            "app/app/run.py",
            1,
            "imports shared.Order (2 in all), which shared exports, with no dependency on it",
            "shared",
        ),
    )


def test_a_test_reaches_another_repository_by_import_never_by_its_name_alone() -> None:
    app = {
        "app/__init__.py": "",
        "tests/test_models.py": "import app\n",
        "tests/test_shared.py": "import shared.models\n",
    }
    links, _ = linked({"shared": SHARED, "app": app}, ON_SHARED)
    covers = [one for one in links if one.kind == "covers"]
    assert covers == [Link("covers", "app/tests/test_shared.py", 0, "shared/src/shared/models.py")]


def test_a_withheld_dependency_file_is_reached_and_says_at_least() -> None:
    links, _ = linked(
        {"shared": SHARED, "app": {"app/run.py": "from shared.models import Order\n"}},
        ON_SHARED,
        unread={"shared": {"src/shared/models.py": "holds a secret"}},
    )
    on_the_way = ("shared/src/shared/__init__.py",)  # Python runs the package on the way
    assert links == (Link("imports", "app/app/run.py", 1, "shared/src/shared/models.py", "", (), on_the_way),)


def test_a_consumer_s_uses_of_another_repository_s_code_cross_with_their_kind_and_dispatch() -> None:
    """The owner's questions of 2026-12-08, who calls this and what does a change affect, across repositories: the
    consumer's own graph reads another repository's code as outside; its build with its dependencies resolves it."""
    shared = {**SHARED, "src/shared/models.py": "class Order:\n    def total(self):\n        return 0\n"}
    run = (
        "from shared import Order\nimport shared.models\nfrom app.local import helper\n\n\n"
        "def report(order: Order):\n    return order.total()\n\n\n"
        "def make():\n    helper()\n    return Order()\n\n\n"
        "class Big(Order):\n    def total(self):\n        return super().total() + self.extra()\n\n"
        "    def extra(self):\n        return shared.models.Order.total(self)\n\n\n"
        "def untyped(o):\n    return o.total()\n"
    )
    app = {"app/__init__.py": "", "app/run.py": run, "app/local.py": "def helper():\n    pass\n"}
    _links, uses, _findings = crossed({"shared": shared, "app": app}, ON_SHARED)
    order, total = "shared/src/shared/models.py::Order", "shared/src/shared/models.py::Order.total"
    here = "app/app/run.py"
    # Each the consumer's own graph found outside; its own answers (`helper`, `self.extra`) and a call no graph
    # resolves (`o.total`, an untyped parameter's) are never among them.
    assert uses == (
        Use(here, "Big", 15, "Order", "base", "local", symbol=order, last=15),
        # each call reaching a method says what its name was looked up on (codegraph 0.5.0, `Use.on`, amb #1271)
        Use(
            here,
            "Big.extra",
            20,
            "shared.models.Order.total",
            "call",
            "local",
            symbol=total,
            arguments=("",),
            last=20,
            on="class",
        ),
        Use(here, "Big.total", 17, "super().total", "call", "local", symbol=total, last=17, on="object"),
        Use(here, "make", 12, "Order", "call", "local", symbol=order, last=12),
        Use(here, "report", 6, "Order", "annotation", "local", symbol=order, last=6),
        Use(here, "report", 7, "order.total", "call", "local", symbol=total, dispatch=True, last=7, on="object"),
    )


def test_a_use_two_repositories_answer_stays_ambiguous() -> None:
    twin = {"src/shared/__init__.py": "", "src/shared/models.py": "def f():\n    pass\n"}
    app = {"app/run.py": "from shared.models import f\n\n\ndef go():\n    f()\n"}
    _links, uses, _ = crossed(
        {"one": twin, "two": twin, "app": app}, [Pin("app", "one", "path"), Pin("app", "two", "path")]
    )
    both = ("one/src/shared/models.py", "two/src/shared/models.py")
    assert uses == (Use("app/app/run.py", "go", 5, "f", "call", "ambiguous", candidates=both, last=5),)


def test_the_consumer_s_own_answer_of_a_use_stands() -> None:
    """A copy of the dependency's package in the consumer: its own graph answers the call, so the build with the
    dependency, where both copies answer, is no link."""
    app = {"shared/__init__.py": "from .models import Order\n", "shared/models.py": "class Order:\n    pass\n"}
    app["app/run.py"] = "from shared import Order\n\n\ndef go():\n    Order()\n"
    assert crossed({"shared": SHARED, "app": app}, ON_SHARED)[1] == ()
