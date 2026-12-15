"""Python's own receivers (codegraph 0.5.0, the owner's approval of 2026-12-15, adk-review's yes on the shape in amb
#1257-#1262): a member of a value Python's own type holds is no use, never `external`; any other builtin's result is
of no class known, its member's call kept, unresolved, by its name as written."""

from __future__ import annotations

from conftest import graph

JOB = "class Job:\n    def run(self):\n        pass\n"


def calls(code: str, user: str = "f") -> list[tuple[str, str]]:
    """Each call of a member in `user`'s code, by its name and status."""
    g = graph({"m.py": JOB + code})
    return sorted(
        (one.name, one.status) for one in g.uses if one.user == user and one.kind == "call" and "." in one.name
    )


def test_a_builtin_function_s_result_is_of_no_class_known() -> None:
    """`next(it)`, `getattr(o, "a")`, `max(items)` and `type(o)` may give an object of a class here (CPython 3.14:
    `next(iter([Job()])).run()` runs `Job.run`), and an object declared `object` or `type` may be any: a member's call
    on one is kept, unresolved, a lead of `possible_callers`, never dropped as Python's own (0.4.1 dropped them)."""
    code = (
        "def f(it, o, items, a: object, k: type):\n    x = next(it)\n    x.run()\n    y = getattr(o, 'a')\n"
        "    y.run()\n    z = max(items)\n    z.run()\n    t = type(o)\n    t.run(o)\n    a.run()\n    k.run(o)\n"
    )
    assert calls(code) == [(name, "unresolved") for name in ("a.run", "k.run", "t.run", "x.run", "y.run", "z.run")]
    g = graph({"m.py": JOB + code})
    assert len(g.possible_callers("m.py::Job.run")) == 6


def test_a_builtin_function_whose_result_python_documents_as_its_own_gives_no_use() -> None:
    """`open()` gives an `io` object, `sorted()` a new list, `vars(o)` an object's `__dict__` (CPython 3.14's documented
    results): Python's own, no use, as today, and so does a classmethod of a builtin type (`dict.fromkeys`)."""
    code = (
        "def f(p, items):\n    h = open(p)\n    h.read()\n    s = sorted(items)\n    s.index(1)\n"
        "    d = dict.fromkeys(items)\n    d.get(1)\n    with open(p) as w:\n        w.read()\n"
        "    v = vars(p)\n    v.items()\n"
    )
    assert calls(code) == []
