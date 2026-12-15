"""A class defined inside a function, and its members: definitions of their own, named as CPython's `__qualname__`
names them (`outer.<locals>.Local`, `Local.m.<locals>.Inner`), their code's uses read as any class's (codegraph 0.5.0,
item 5, amb #1214/#1215; the id agreed with adk-review in #1219). A function inside a function, and a function's own
variables, stay none: only classes, and their members. Each answer here was checked under CPython 3.14."""

from __future__ import annotations

from conftest import graph

from codegraph import Graph, Symbol, build, diff
from codegraph.extract import extract
from codegraph.reach import innermost, within

NESTED = """\
def outer(flag):
    count = 1

    def helper():
        class Deep:
            def run(self):
                return 1

        return Deep

    class Local(Base):
        size = 3

        def __init__(self):
            self.items = []

        def m(self):
            class Inner:
                pass

            return Inner

        class Nested:
            def k(self):
                pass

    return Local


class Holder:
    def make(self):
        class Made:
            pass

        return Made


class Base:
    pass
"""


def _kinds(g: Graph) -> dict[str, str]:
    return {one.qualname: one.kind for one in g.symbols}


def sites(g: Graph, user: str, *kinds: str) -> list[tuple]:
    """A definition's uses, each `(line, name, kind, status, reached, dispatch)`, of the kinds given, or all."""
    return [
        (one.line, one.name, one.kind, one.status, one.symbol or one.target or one.candidates or "", one.dispatch)
        for one in g.uses
        if one.user_id == user and (not kinds or one.kind in kinds)
    ]


def test_a_class_inside_a_function_and_its_members_are_named_as_cpython_names_them() -> None:
    """CPython 3.14's `__qualname__` of each: `outer.<locals>.Local`, `outer.<locals>.helper.<locals>.Deep` through a
    function that is none, `outer.<locals>.Local.m.<locals>.Inner` in a method, `Holder.make.<locals>.Made`. A local
    class's members are a class's: its methods, its body's variables, the attributes its methods set, a nested class.
    The function's own variable (`count`) and the function inside it (`helper`) are no definitions."""
    assert _kinds(graph({"m.py": NESTED})) == {
        "outer": "function",
        "outer.<locals>.helper.<locals>.Deep": "class",
        "outer.<locals>.helper.<locals>.Deep.run": "method",
        "outer.<locals>.Local": "class",
        "outer.<locals>.Local.size": "variable",
        "outer.<locals>.Local.__init__": "method",
        "outer.<locals>.Local.items": "variable",
        "outer.<locals>.Local.m": "method",
        "outer.<locals>.Local.m.<locals>.Inner": "class",
        "outer.<locals>.Local.Nested": "class",
        "outer.<locals>.Local.Nested.k": "method",
        "Holder": "class",
        "Holder.make": "method",
        "Holder.make.<locals>.Made": "class",
        "Base": "class",
    }


def test_a_local_class_runs_from_its_first_decorator_to_its_last_line() -> None:
    lines = {one.qualname: (one.first, one.head, one.last) for one in graph({"m.py": NESTED}).symbols}
    assert lines["outer.<locals>.Local"] == (11, 11, 25)
    assert lines["outer.<locals>.Local.m"] == (17, 17, 21)


def test_a_class_a_function_defines_again_in_one_list_is_the_later_and_one_in_a_branch_is_both() -> None:
    """As at a module's top (`_forget`): in one list of statements Python binds the later class, so the earlier one's
    members are none of it; in two branches of an `if`, either may be the class, and both bodies' members are kept."""
    source = (
        "def again():\n    class A:\n        def run(self): pass\n    class A:\n        def go(self): pass\n"
        "def branch(flag):\n    if flag:\n        class B:\n            def a(self): pass\n"
        "    else:\n        class B:\n            def b(self): pass\n"
    )
    kinds = _kinds(graph({"m.py": source}))
    assert {name for name in kinds if name.startswith("again.")} == {"again.<locals>.A", "again.<locals>.A.go"}
    assert {name for name in kinds if name.startswith("branch.")} == {
        "branch.<locals>.B",
        "branch.<locals>.B.a",
        "branch.<locals>.B.b",
    }


def test_a_class_whose_name_its_function_declares_global_stays_none_of_the_graph_s() -> None:
    """CPython binds it at the module's top and names it by its name alone (`C`, `C.m`, `C.m.<locals>.D`), never under
    the function: not named so, it stays none of the graph's, all inside it, and its code its function's, as before,
    a function's own import in it read as its function's (27 of the standard library's and site-packages' 6,413 class
    statements in functions; a guard, as before)."""
    source = (
        "def make():\n    global C\n    class C:\n        def m(self):\n            from lib import helper\n"
        "            helper()\n            class D:\n                pass\n            return D\n    return C()\n"
    )
    g = graph({"m.py": source, "lib.py": "def helper():\n    pass\n"})
    assert {one.qualname: one.kind for one in g.symbols if one.path == "m.py"} == {"make": "function"}
    assert sites(g, "m.py::make", "call") == [
        (6, "helper", "call", "local", "lib.py::helper", False),
        (10, "C", "call", "unresolved", "", False),
    ]
    assert {one.user for one in g.uses if one.path == "m.py"} == {"make"}


LOCAL = """\
def outer():
    class Local:
        def __init__(self):
            pass

        def m(self):
            return self.n()

        def n(self):
            return Local.make()

        @classmethod
        def make(cls):
            return cls()

    item = Local()
    item.m()
    typed: Local = make_one()
    typed.n()
    return Local


def make_one():
    pass


def elsewhere():
    return Local()
"""


def test_a_local_class_is_called_by_its_name_in_its_function_and_its_methods_by_its_object() -> None:
    """adk-review's ask (amb #1214 item 5): `Local()` in `outer` calls the class, its `__init__` among `callers`; an
    object it makes and a declared type naming it read its members; `self.n()` dispatches to `Local.n`, and a class
    method's `cls()` makes the class. CPython 3.14 runs each. Returning the class reads it."""
    g = graph({"m.py": LOCAL})
    local = "m.py::outer.<locals>.Local"
    assert sites(g, "m.py::outer") == [
        (16, "Local", "call", "local", local, False),
        (17, "item.m", "call", "local", f"{local}.m", False),
        (18, "Local", "annotation", "local", local, False),
        (18, "make_one", "call", "local", "m.py::make_one", False),
        (19, "typed.n", "call", "local", f"{local}.n", True),
        (20, "Local", "read", "local", local, False),
    ]
    assert sites(g, f"{local}.m") == [(7, "self.n", "call", "local", f"{local}.n", True)]
    assert sites(g, f"{local}.n") == [(10, "Local.make", "call", "local", f"{local}.make", False)]
    assert sites(g, f"{local}.make") == [(14, "cls", "call", "local", local, True)]
    assert sorted({one.user_id for one in g.callers(f"{local}.__init__")}) == ["m.py::outer", f"{local}.make"]


def test_nothing_outside_the_function_reaches_its_class_by_name() -> None:
    """The class's name is a local of `outer`: `elsewhere` reads the module's `Local`, bound nowhere (CPython 3.14:
    NameError), so its call reaches nothing; a module's class of the same name is the one `elsewhere` reaches, and the
    local one is `outer`'s alone."""
    g = graph({"m.py": LOCAL})
    assert sites(g, "m.py::elsewhere") == [(28, "Local", "call", "unresolved", "", False)]
    shadowed = graph({"m.py": LOCAL + "\n\nclass Local:\n    pass\n"})
    assert sites(shadowed, "m.py::elsewhere") == [(28, "Local", "call", "local", "m.py::Local", False)]
    assert sites(shadowed, "m.py::outer")[0] == (16, "Local", "call", "local", "m.py::outer.<locals>.Local", False)


def test_a_local_class_s_name_bound_another_way_too_is_read_by_the_bindings_that_reach_the_call() -> None:
    """Never guessed (`_Flow`): where the class may be the name's value or another may, the call reaches nothing; where
    only the class's binding reaches it, the class. CPython 3.14: `wrapped(True)` calls what `make_one` returned."""
    source = (
        "def wrapped(flag):\n    class Local:\n        pass\n    if flag:\n        Local = make_one()\n"
        "    return Local()\n"
        "def before():\n    class Local:\n        pass\n    first = Local()\n    Local = make_one()\n    return first\n"
        "def make_one():\n    pass\n"
    )
    g = graph({"m.py": source})
    assert sites(g, "m.py::wrapped", "call") == [
        (5, "make_one", "call", "local", "m.py::make_one", False),
        (6, "Local", "call", "unresolved", "", False),
    ]
    assert sites(g, "m.py::before", "call")[0] == (10, "Local", "call", "local", "m.py::before.<locals>.Local", False)


def test_a_function_inside_a_function_stays_its_enclosing_definition_s_code() -> None:
    """Unchanged: a nested function is no definition, so what it uses its enclosing one does, and calling it is no use;
    a class it defines is its own (`outer.<locals>.helper.<locals>.Deep`), called there."""
    g = graph({"m.py": NESTED})
    deep = "m.py::outer.<locals>.helper.<locals>.Deep"
    assert sites(g, "m.py::outer", "read") == [
        (9, "Deep", "read", "local", deep, False),
        (27, "Local", "read", "local", "m.py::outer.<locals>.Local", False),
    ]
    assert not any(one.name == "helper" for one in g.uses)


BASES = {
    "m.py": (
        "from lib import Shared\n"
        "def made(Base):\n    class FromParameter(Base):\n        pass\n    return FromParameter\n"
        "def imported():\n    from lib import Base\n    class FromImport(Base):\n        pass\n    return FromImport\n"
        "def sibling():\n    class First(Shared):\n        def run(self):\n            pass\n"
        "    class Second(First):\n        def go(self):\n            self.run()\n            super().run()\n"
        "    return Second\n"
        "def later():\n    class AfterIt(Base):\n        pass\n    return AfterIt\n"
        "class Base:\n    def run(self):\n        pass\n"
    ),
    "lib.py": "class Base:\n    pass\nclass Shared:\n    pass\n",
}


def test_a_local_class_s_base_is_read_where_its_function_reads_the_name() -> None:
    """Python reads a base as the class statement runs, in the function: a parameter's value (none here, though the
    module defines `Base`), the function's own import, a class it defined before, and the module's name, bound by the
    time the function is called, after `later` is defined (CPython 3.14: `later()`'s class has the module's `Base`)."""
    g = graph(BASES)
    targets = {one.symbol: one.target for one in g.inherits}
    assert targets == {
        "m.py::made.<locals>.FromParameter": "",
        "m.py::imported.<locals>.FromImport": "lib.py::Base",
        "m.py::sibling.<locals>.First": "lib.py::Shared",
        "m.py::sibling.<locals>.Second": "m.py::sibling.<locals>.First",
        "m.py::later.<locals>.AfterIt": "m.py::Base",
    }
    assert g.lookup("m.py::sibling.<locals>.Second", "run") == ("m.py::sibling.<locals>.First.run",)
    second = "m.py::sibling.<locals>.Second.go"
    assert sites(g, second) == [
        (17, "self.run", "call", "local", "m.py::sibling.<locals>.First.run", True),
        (18, "super().run", "call", "local", "m.py::sibling.<locals>.First.run", False),
    ]
    assert g.overrides("m.py::Base.run") == ()
    assert g.overrides("m.py::sibling.<locals>.First.run") == ()


def test_a_local_class_s_base_is_read_by_the_bindings_that_reach_its_class_statement() -> None:
    """A name the function binds again after the class statement (`del B`, CPython's test_gc `test_newinstance`) binds
    nothing the base reads there: the base is the class made before (CPython 3.14: `C.__bases__` is `(B, A)`); where a
    binding of another value may reach the statement, the base is none, never guessed."""
    source = (
        "def made(flag):\n    class A:\n        pass\n    class B:\n        pass\n    class C(B, A):\n        pass\n"
        "    del B\n    if flag:\n        A = make_one()\n    class D(A):\n        pass\n    return C, D\n"
        "def make_one():\n    pass\n"
    )
    targets = {(one.symbol, one.base): one.target for one in graph({"m.py": source}).inherits}
    assert targets == {
        ("m.py::made.<locals>.C", "A"): "m.py::made.<locals>.A",
        ("m.py::made.<locals>.C", "B"): "m.py::made.<locals>.B",
        ("m.py::made.<locals>.D", "A"): "",
    }


def test_a_local_class_s_base_use_reaches_what_its_inherit_does() -> None:
    """A class's base reaches what `Inherit` resolves it to, so the two never disagree: a local class's too."""
    g = graph(BASES)
    bases = {(one.user, one.name): one.symbol for one in g.uses if one.kind == "base"}
    assert bases == {
        ("imported.<locals>.FromImport", "Base"): "lib.py::Base",
        ("sibling.<locals>.First", "Shared"): "lib.py::Shared",
        ("sibling.<locals>.Second", "First"): "m.py::sibling.<locals>.First",
        ("later.<locals>.AfterIt", "Base"): "m.py::Base",
    }


def test_a_local_subclass_s_override_may_run_for_a_call_on_its_base() -> None:
    """A local class below a module's class: a call dispatching to the base's method may run its override."""
    source = (
        "class Base:\n    def run(self):\n        pass\n    def go(self):\n        self.run()\n"
        "def make():\n    class Fast(Base):\n        def run(self):\n            pass\n    return Fast\n"
    )
    g = graph({"m.py": source})
    assert g.overrides("m.py::Base.run") == ("m.py::make.<locals>.Fast.run",)
    assert [one.user_id for one in g.callers("m.py::make.<locals>.Fast.run")] == ["m.py::Base.go"]


def test_an_attribute_a_local_class_s_method_sets_types_its_object_s_member() -> None:
    """Receiver types (item 1) apply as to any class: `self.helper = Helper()` in `__init__`, `Helper` another local
    class of the function, makes `self.helper.run()` a call of `Helper.run` (CPython 3.14 runs it)."""
    source = (
        "def build():\n    class Helper:\n        def run(self):\n            pass\n"
        "    class Owner:\n        def __init__(self):\n            self.helper = Helper()\n"
        "        def go(self):\n            self.helper.run()\n    return Owner\n"
    )
    g = graph({"m.py": source})
    assert ("m.py::build.<locals>.Helper.run", "call") in {
        (one.symbol, one.kind) for one in g.uses if one.user == "build.<locals>.Owner.go"
    }


def test_a_changed_line_in_a_local_class_s_method_is_that_method_and_the_function_holds_its_classes() -> None:
    """reach.py: the innermost definition holding a line is the local class's method, never the function around it;
    a changed function holds its local classes and their members (`within`)."""
    symbols = graph({"m.py": NESTED}).symbols
    assert innermost(symbols, [18, 2]) == ({"outer.<locals>.Local.m.<locals>.Inner", "outer"}, [])
    assert innermost(symbols, [21]) == ({"outer.<locals>.Local.m"}, [])
    g = graph({"m.py": NESTED})
    assert within(g, ["m.py::outer"]) >= {"m.py::outer.<locals>.Local.m", "m.py::outer.<locals>.Local.items"}


REMOVED = (
    "from pkg_outside import *\n"
    "def outer():\n"
    "    class Local:\n"
    "        def m(self):\n"
    "            return self.n()\n"
    "        def n(self):\n"
    "            pass\n"
    "    Local.n(Local())\n"
    "    return Local\n"
)


def test_a_method_removed_from_a_local_class_breaks_its_calls_even_where_a_star_import_may_bind_names() -> None:
    """delta.py pairs by id and by user: a local class's ids are the same on both sides, and `self.n()` and
    `Local.n(...)` are broken where `n` is removed (CPython 3.14: AttributeError). A star import binds names at the
    module's top alone, never a function's local: `Local` is still the function's class, so the call through its name
    is broken, never a lead, where a module's own class's would be one."""
    delta = diff(
        graph({"m.py": REMOVED}), graph({"m.py": REMOVED.replace("        def n(self):\n            pass\n", "")})
    )
    assert [one.qualname for one in delta.removed] == ["outer.<locals>.Local.n"]
    assert sorted((one.head.user, one.head.name, one.lost) for one in delta.broken_uses) == [
        ("outer", "Local.n", "m.py::outer.<locals>.Local.n"),
        ("outer.<locals>.Local.m", "self.n", "m.py::outer.<locals>.Local.n"),
    ]
    assert not delta.possibly_broken


def test_a_local_class_removed_while_its_function_still_calls_it_is_a_lead_where_a_star_may_bind_the_name() -> None:
    """Once the class is gone, its name is read from the module's top, where a star import from outside may bind any
    name: a lead, as for a module's own definition; with no such star, broken (CPython 3.14: NameError)."""
    source = "def outer():\n    class Local:\n        pass\n    return Local()\n"
    head = "def outer():\n    return Local()\n"
    starred = diff(
        graph({"m.py": "from pkg_outside import *\n" + source}), graph({"m.py": "from pkg_outside import *\n" + head})
    )
    assert [one.name for one in starred.possibly_broken] == ["Local"] and not starred.broken_uses
    plain = diff(graph({"m.py": source}), graph({"m.py": head}))
    assert [(one.head.name, one.lost) for one in plain.broken_uses] == [("Local", "m.py::outer.<locals>.Local")]


def test_the_words_of_a_local_class_are_its_names_never_python_s_marker() -> None:
    """`Graph.matching` splits names into words: `<locals>` is CPython's marker, no word of the code's."""
    g = graph({"m.py": NESTED})
    assert not g.matching("locals")
    assert [one.qualname for one, _count in g.matching("nested")] == [
        "outer.<locals>.Local.Nested",
        "outer.<locals>.Local.Nested.k",
    ]


def test_a_graph_with_local_classes_reads_back_as_written_and_its_facts_are_extract_s() -> None:
    """`from_json` holds a qualified name with `<locals>` as any: every record on a definition it holds."""
    g = graph({"m.py": NESTED, "b.py": BASES["m.py"], "lib.py": BASES["lib.py"]})
    assert Graph.from_json(g.to_json()) == g
    facts = extract("m.py", NESTED)
    assert build({"m.py": NESTED}, commit="c", extracted={"m.py": facts}) == build({"m.py": NESTED}, commit="c")
    assert all(isinstance(one, Symbol) for one in facts.symbols)


def test_a_local_class_named_as_a_builtin_is_the_class_python_s_own_type_staying_python_s() -> None:
    """Where Python's own receivers meet local classes (codegraph 0.5.0): a class the function makes under a builtin's
    name is that class, its object's members its own (CPython 3.14: `type(items).__qualname__` is
    `outer.<locals>.list`); a value declared the builtin `dict` is still Python's own, its member no use."""
    source = (
        "def outer():\n    class list:\n        def first(self):\n            return 1\n"
        "    items = list()\n    items.first()\n    plain: dict = {}\n    plain.items()\n    return items\n"
    )
    assert sites(graph({"m.py": source}), "m.py::outer") == [
        (5, "list", "call", "local", "m.py::outer.<locals>.list", False),
        (6, "items.first", "call", "local", "m.py::outer.<locals>.list.first", False),
    ]


def test_a_receiver_of_python_s_own_type_in_a_local_class_s_method_is_still_python_s_own() -> None:
    """Where the two rules meet (codegraph 0.5.0): in a local class's method, a declared `dict`'s member, a declared
    `list[str]`'s, `str(d)`'s and a literal's are Python's own, no use, though the local class's base here defines an
    `items` (it is no class below `dict`); `self.items()` reaches that base's method (CPython 3.14 runs each so)."""
    source = (
        "class Base:\n    def items(self):\n        pass\n\n\ndef outer():\n    class Local(Base):\n"
        "        def read(self, d: dict, names: list[str]):\n            d.items()\n            names.append('x')\n"
        "            s = str(d)\n            s.upper()\n            ''.join(names)\n            self.items()\n"
        "            return {}.get('k')\n    return Local\n"
    )
    assert sites(graph({"m.py": source}), "m.py::outer.<locals>.Local.read") == [
        (14, "self.items", "call", "local", "m.py::Base.items", True),
    ]
