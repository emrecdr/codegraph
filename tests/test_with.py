"""The two calls a `with` makes that the code does not write, `__enter__` and `__exit__` (codegraph 0.5.6, amb #1583,
#1585): nothing said who runs an `__exit__` a change breaks, and of the calls that ran in five projects' tests this was
the shape missed most often. Each answer here is checked against what CPython runs."""

from __future__ import annotations

import sys
import time
import types

import pytest
from conftest import graph

from codegraph import Graph, Use, diff

LIB = """import contextlib
import threading
from typing import TypeVar

T = TypeVar("T")
RAN = []


class Client:
    def __enter__(self): RAN.append("Client.__enter__"); return self
    def __exit__(self, *a): RAN.append("Client.__exit__")
    async def __aenter__(self): RAN.append("Client.__aenter__"); return self
    async def __aexit__(self, *a): RAN.append("Client.__aexit__")


class Sub(Client):
    def __exit__(self, *a): RAN.append("Sub.__exit__")


class Outer(contextlib.AbstractContextManager):
    def __exit__(self, *a): RAN.append("Outer.__exit__")


class Holder:
    def __init__(self):
        self.client = Client()
        self.lock = threading.Lock()


LOCK = Client()


def make() -> Client: return Client()
"""
METHODS = ("__enter__", "__exit__", "__aenter__", "__aexit__")
#: A function's body, the line each implied call stands at, and the method of lib.py it runs.
RUN = {
    "a class made there": ("with lib.Client(): pass", [(4, "Client.__enter__"), (4, "Client.__exit__")]),
    "a name": ("c = lib.Client()\n    with c: pass", [(5, "Client.__enter__"), (5, "Client.__exit__")]),
    "an attribute": ("h = lib.Holder()\n    with h.client: pass", [(5, "Client.__enter__"), (5, "Client.__exit__")]),
    "a module's object": ("with lib.LOCK: pass", [(4, "Client.__enter__"), (4, "Client.__exit__")]),
    "a function's declared return": ("with lib.make(): pass", [(4, "Client.__enter__"), (4, "Client.__exit__")]),
    "each item at its own line": (
        "with (\n        lib.Client() as a,\n        lib.Sub() as b,\n    ): pass",
        [(5, "Client.__enter__"), (5, "Client.__exit__"), (6, "Client.__enter__"), (6, "Sub.__exit__")],
    ),
    "a name the with binds again": (
        "c = open\n    with lib.Client() as c: pass",
        [(5, "Client.__enter__"), (5, "Client.__exit__")],
    ),
    "async with": (
        "async def go():\n        async with lib.Client(): pass\n    asyncio.run(go())",
        [(5, "Client.__aenter__"), (5, "Client.__aexit__")],
    ),
    "what a base outside gives is not said": ("with lib.Outer(): pass", [(4, "Outer.__exit__")]),
    "an object outside": ("with lib.Holder().lock, threading.Lock(), open(__file__): pass", []),
}


def implied(held: Graph) -> list[Use]:
    """Each call of a context manager's method in use.py, which writes none."""
    return [one for one in held.uses if one.path == "use.py" and one.name.rpartition(".")[2] in METHODS]


@pytest.mark.parametrize(("body", "runs"), RUN.values(), ids=RUN)
def test_a_with_calls_its_item_s_enter_and_exit(
    body: str, runs: list[tuple[int, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    use = f"import asyncio, threading\nimport lib\ndef run():\n    {body}\n"
    lib = types.ModuleType("lib")
    exec(LIB, lib.__dict__)
    monkeypatch.setitem(sys.modules, "lib", lib)
    held: dict = {"__file__": __file__}
    exec(use, held)
    held["run"]()
    assert sorted(lib.RAN) == sorted(name for _line, name in runs)
    said = implied(graph({"lib.py": LIB, "use.py": use}))
    assert sorted((one.line, one.symbol.partition("::")[2]) for one in said) == sorted(runs)
    assert {(one.kind, one.status, one.on) for one in said} <= {("call", "local", "object")}
    assert {one.arguments for one in said if one.name.endswith("enter__")} <= {()}
    assert {one.arguments for one in said if one.name.endswith("exit__")} <= {("", "", "")}


def test_the_calls_of_a_with_are_callers_written_by_the_item_and_its_last_line() -> None:
    use = "from lib import Client\ndef run():\n    with Client(\n    ) as c:\n        pass\n"
    held = graph({"lib.py": LIB, "use.py": use})
    assert [(one.user, one.name, one.line, one.last) for one in held.callers("lib.py::Client.__exit__")] == [
        ("run", "Client().__exit__", 3, 4)
    ]
    assert "lib.py::Client.__enter__" in {one.symbol for one in held.callees("use.py::run")}


def test_a_with_over_an_object_a_subclass_may_be_dispatches() -> None:
    use = "from lib import Client\ndef run(c: Client):\n    with c: pass\n"
    held = graph({"lib.py": LIB, "use.py": use})
    assert [one.dispatch for one in implied(held)] == [True, True]
    assert [one.user for one in held.callers("lib.py::Sub.__exit__")] == ["run"]


@pytest.mark.parametrize("item", ["x", "xs[0]", "x if x else None", "make()"])
def test_a_with_over_an_object_not_known_is_no_record(item: str) -> None:
    """Kept unresolved, each was a lead to every `__exit__` near it, and a break where a class became a function
    `contextlib.contextmanager` decorates (review rounds 1 and 2 of 0.5.6). A limit, which codegraph_rag names."""
    use = f"from lib import Client\ndef make(): return [Client()][0]\ndef run(x, xs):\n    with {item}: pass\n"
    held = graph({"lib.py": LIB, "use.py": use})
    assert implied(held) == []
    assert held.possible_callers("lib.py::Client.__exit__") == ()


def test_a_class_itself_managed_runs_none_of_its_own_methods() -> None:
    """Python looks the method up on the object's class, here `type`."""
    with pytest.raises(TypeError, match="does not support the context manager protocol"), type("Client", (), {}):
        pass
    held = graph({"lib.py": LIB, "use.py": "from lib import Client\ndef run():\n    with Client: pass\n"})
    assert held.callers("lib.py::Client.__enter__") == ()


@pytest.mark.parametrize("item", ["super()", "super(Sub, self)"])
def test_a_with_over_super_runs_no_method_of_a_base(item: str) -> None:
    """Python looks a `with`'s methods up on the type of the object, and `super` holds none (CPython 3.14: TypeError):
    0.5.6 read a certain call of the base's."""
    text = "class Base:\n    def __enter__(self): return self\n    def __exit__(self, *a): pass\n"
    text += f"class Sub(Base):\n    def go(self):\n        with {item}: pass\n"
    held: dict = {}
    exec(text, held)
    with pytest.raises(TypeError, match="context manager"):
        held["Sub"]().go()
    assert implied(graph({"use.py": text})) == []


def test_a_with_over_an_object_of_one_of_two_classes_may_run_either_s_methods() -> None:
    text = "class A:\n    def __enter__(self): return self\n    def __exit__(self, *a): pass\nclass B(A):\n"
    text += "    def __enter__(self): return self\n    def __exit__(self, *a): pass\n"
    text += "def go(flag):\n    if flag: held = A()\n    else: held = B()\n    with held: pass\n"
    calls = [(one.status, one.candidates) for one in implied(graph({"use.py": text}))]
    methods = ("__enter__", "__exit__")
    assert calls == [("ambiguous", (f"use.py::A.{one}", f"use.py::B.{one}")) for one in methods]


@pytest.mark.parametrize("item", ["lib.each", "lib.nope", "gone", "lib"])
def test_a_with_that_reaches_a_module_s_file_alone_is_no_record(item: str) -> None:
    """A name of a module here whose value is not read, one it lacks, and the module itself: 0.5.6 gave each `with` two
    calls that reach the module's file, `local`, where nothing says what runs."""
    lib = "import threading\nfor each in [threading.Lock()]: pass\n"
    use = f"import lib\nfrom lib import gone\ndef go():\n    with {item}: pass\n"
    assert implied(graph({"lib.py": lib, "use.py": use})) == []


def test_the_item_s_own_reads_stand_once() -> None:
    use = "from lib import LOCK, Holder\nH = Holder()\ndef run():\n    with LOCK, H.client: pass\n"
    held = graph({"lib.py": LIB, "use.py": use})
    read = [(one.name, one.symbol) for one in held.uses if one.user == "run" and one.kind == "read"]
    assert read == [("H", "use.py::H"), ("H.client", "lib.py::Holder.client"), ("LOCK", "lib.py::LOCK")]


#: The head's `__exit__`, or `__enter__`, what CPython 3.14 raises in the `with`, and what `diff` says of it.
BROKEN = {
    "exit removed": ("def __enter__(self): return self", TypeError, ["broken"]),
    "exit that takes no arguments": (
        "def __enter__(self): return self\n    def __exit__(self): pass",
        TypeError,
        ["too many"],
    ),
    "enter that asks for one": (
        "def __enter__(self, wait): return self\n    def __exit__(self, *a): pass",
        TypeError,
        ["missing"],
    ),
    "exit by three names": (
        "def __enter__(self): return self\n    def __exit__(self, kind, value, trace): pass",
        None,
        [],
    ),
}


@pytest.mark.parametrize(("body", "raises", "said"), BROKEN.values(), ids=BROKEN)
def test_a_changed_method_breaks_the_with_that_runs_it(
    body: str, raises: type[Exception] | None, said: list[str]
) -> None:
    base = "class Client:\n    def __enter__(self): return self\n    def __exit__(self, *a): pass\n"
    head = f"class Client:\n    {body}\n"
    use = "def run():\n    with Client(): pass\n"
    held: dict = {}
    exec(head + use, held)
    if raises is None:
        held["run"]()
    else:
        with pytest.raises(raises):
            held["run"]()
    call = "from lib import Client\n" + use
    delta = diff(graph({"lib.py": base, "use.py": call}), graph({"lib.py": head, "use.py": call}))
    assert ["broken" for _ in delta.broken_uses] + [one.why for one in delta.misfits] == said


#: How a method says it returns the object it is called on, before typing's `Self`, and whether it does.
OWN = {
    "from typing import TypeVar\nT = TypeVar('T')\nclass Client:\n    def __enter__(self: T) -> T": True,
    "class Client:\n    def __enter__[T](self: T) -> T": True,
    "from typing import TypeVar\nT = TypeVar('T')\nclass Client:\n    def __enter__(self) -> T": False,
}


@pytest.mark.parametrize(("head", "own"), OWN.items(), ids=["a module's variable", "its own", "another's"])
def test_a_method_declared_to_return_its_first_parameter_s_type_variable_returns_its_own_class(
    head: str, own: bool
) -> None:
    lib = f"{head}: return self\n    def __exit__(self, *a): pass\n    def go(self): return 'went'\n"
    use = "def run():\n    with Client() as c:\n        return c.go()\n"
    held: dict = {}
    exec(lib + use, held)
    assert held["run"]() == "went"
    g = graph({"lib.py": lib, "use.py": "from lib import Client\n" + use})
    assert [one.line for one in g.callers("lib.py::Client.go")] == ([4] if own else [])


#: A method that returns its first parameter's type variable, how it is called, and what the graph says of the call of
#: `go` on what it gives: the status, and what the member was looked up on.
FIRST = {
    "@classmethod\n    def make[T](cls: type[T]) -> T: return cls()": ("Shop.make().go()", "local", "object"),
    "@classmethod\n    def make[T](cls: T) -> T: return cls": ("Shop.make().go(Shop())", "unresolved", ""),
    "@staticmethod\n    def make[T](x: T) -> T: return x": ("Shop.make(Other()).go()", "unresolved", ""),
}


@pytest.mark.parametrize(("method", "said"), FIRST.items(), ids=["its class's object", "the class", "a static method"])
def test_a_first_parameter_s_type_variable_is_the_method_s_class_only_where_python_gives_it_the_object(
    method: str, said: tuple[str, str, str]
) -> None:
    """The simplify pass of 0.5.6: a static method's `T` is its caller's to give, and it was read as its class."""
    call, status, on = said
    lib = "class Other:\n    def go(self): return 'Other'\nclass Shop:\n    def go(self): return 'Shop'\n"
    text = f"{lib}    {method}\ndef run(): return {call}\n"
    held: dict = {}
    exec(text, held)
    assert held["run"]() == ("Other" if "Other()" in call else "Shop")
    uses = [one for one in graph({"a.py": text}).uses if one.kind == "call" and one.name.endswith(".go")]
    assert [(one.status, one.symbol, one.on) for one in uses] == [
        (status, "a.py::Shop.go" if status == "local" else "", on)
    ]


@pytest.mark.parametrize(
    "line", ["with lock as lock: pass", "for lock in lock: pass", "with lock as a, a as lock: pass"]
)
def test_a_target_bound_to_what_it_names_is_read_once_at_each_line(line: str) -> None:
    """The simplify pass of 0.5.6: each line's target was read through every line before it, on every way to each, so
    twenty-four such lines took seconds."""
    text = "def run(lock):\n" + f"    {line}\n" * 24
    began = time.process_time()
    graph({"a.py": text})
    assert time.process_time() - began < 1.0


@pytest.mark.parametrize(
    "line", ["lock = lock.y; lock.go()", "lock = lock.y or lock; lock.go()", "lock += 1; lock.go()"]
)
@pytest.mark.parametrize("around", ["while True", "if lock"])
def test_a_name_bound_again_at_many_lines_is_not_read_through_every_binding(line: str, around: str) -> None:
    """Review round 1 of 0.5.7: where no binding says what the name is, each load read them all, the square of the
    lines: this many took twenty seconds (measured)."""
    text = f"def run(lock):\n    {around}:\n" + f"        {line}\n" * 6000
    began = time.process_time()
    g = graph({"a.py": text})
    assert time.process_time() - began < 5.0
    assert {(one.name, one.status) for one in g.uses if one.kind == "call"} == {("lock.go", "unresolved")}


@pytest.mark.parametrize(
    "text",
    [
        "    if f: held = make()\n    held.go()\n" * 6000,
        "    held = make()\n" * 3000 + "    def inner():\n" + "        held.go()\n" * 3000,
    ],
    ids=["each line's read by the next", "all read by a closure"],
)
def test_a_name_many_lines_bind_two_ways_is_read_in_time(text: str) -> None:
    """Each load read every binding that reaches it: the first took ten seconds, the second minutes (measured in review
    round 1 of 0.5.7)."""
    held = "class Held:\n    def go(self): pass\ndef make() -> Held: return Held()\ndef run(f):\n    held = Held()\n"
    began = time.process_time()
    graph({"a.py": held + text})
    assert time.process_time() - began < 5.0


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ("def run(f):\n" + "    held: Held = f()\n    held.go()\n" * 100, "local"),
        ("def run(f):\n" + "    if f: held = Held()\n" * 100 + "    held.go()\n", "local"),
        ("def run(f):\n" + "    held = Held()\n" * 100 + "    def inner(): held.go()\n", "local"),
        ("def test_a(held, f):\n" + "    held = held.strip()\n" * 100 + "    held.go()\n", "unresolved"),
    ],
    ids=["declared at each", "made at each", "made at each, read by a closure", "a fixture's name bound again"],
)
def test_a_name_bound_at_many_lines_is_read_by_what_they_all_say(text: str, status: str) -> None:
    """One binding of each kind stands for them all, never the first alone: a parameter bound again is no more the
    fixture's object (no other test held it: wrong edits made on purpose, in review round 1 of 0.5.7)."""
    held = "import pytest\nclass Held:\n    def go(self): pass\n@pytest.fixture\ndef held(): return Held()\n"
    calls = [one for one in graph({"test_a.py": held + text}).uses if one.name == "held.go"]
    assert calls and {(one.status, one.symbol) for one in calls} == {
        (status, "test_a.py::Held.go" if status == "local" else "")
    }


@pytest.mark.parametrize("line", ["with lock as lock: pass", "for lock in lock: lock.go()"])
@pytest.mark.parametrize("around", ["while True", "if lock"])
def test_a_target_bound_at_many_lines_that_all_reach_each_other_is_not_read_through_every_one(
    line: str, around: str
) -> None:
    """Each such line's binding reaches each other line, so reading a target through them all took the square of the
    lines, a level of depth at a time: this many took ten seconds (measured)."""
    text = f"def run(lock):\n    {around}:\n" + f"        {line}\n" * 2000
    began = time.process_time()
    graph({"a.py": text})
    assert time.process_time() - began < 5.0


#: A function `contextlib` gives a context manager of its own, in place of the class `lock`, each way to write it; and
#: each way to hold what its call gives.
GENERATED = {
    "its name": "from contextlib import contextmanager\n@contextmanager\ndef lock():\n    yield Held()\n",
    "a module's alias": "import contextlib as c\n@c.contextmanager\ndef lock():\n    yield Held()\n",
    "another name": "from contextlib import contextmanager as cm\n@cm\ndef lock():\n    yield Held()\n",
    "a star import": "from contextlib import *\n@contextmanager\ndef lock():\n    yield Held()\n",
    "one a platform": "import sys\nfrom contextlib import contextmanager\nif sys.platform == 'win32':\n"
    "    @contextmanager\n    def lock():\n        yield Held()\n"
    "else:\n    @contextmanager\n    def lock():\n        yield Held()\n",
}
HOLDING = {
    "a call": "def run():\n    with lock() as one: return one.go()\n",
    "a local": "def run():\n    held = lock()\n    with held as one: return one.go()\n",
    "an attribute": "class User:\n    def __init__(self): self.lock = lock()\n    def go(self):\n"
    "        with self.lock as one: return one.go()\ndef run(): return User().go()\n",
    "a helper": "def get(): return lock()\ndef run():\n    with get() as one: return one.go()\n",
}


@pytest.mark.parametrize("use", HOLDING.values(), ids=HOLDING)
@pytest.mark.parametrize("head", GENERATED.values(), ids=GENERATED)
def test_a_class_made_a_function_contextlib_makes_a_context_manager_breaks_no_with(head: str, use: str) -> None:
    """Review rounds 1 and 2 of 0.5.6: each way round 1's reading of the decorator missed was named broken. What it
    yields is of no class known, so its call stays a lead."""
    held = "class Held:\n    def go(self): return 'went'\n"
    kept = "class lock(Held):\n    def __enter__(self): return self\n    def __exit__(self, *a): pass\n"
    for text in (held + kept + use, held + head + use):
        ran: dict = {}
        exec(text, ran)
        assert ran["run"]() == "went"
    before, after = graph({"use.py": held + kept + use}), graph({"use.py": held + head + use})
    assert [one.name.rpartition(".")[2] for one in implied(before)] == ["__enter__", "__exit__"]
    assert implied(after) == []
    assert after.possible_callers("use.py::Held.go") != ()
    assert diff(before, after).broken_uses == ()


def test_a_plain_function_a_class_body_calls_gives_what_it_is_given_never_the_class_s_object() -> None:
    """Review round 1 of 0.5.6: `store = field(Store())` was read as the class's own object, a certain wrong caller."""
    text = (
        "from typing import TypeVar\nT = TypeVar('T')\nclass Store:\n    def save(self): return 'Store'\n"
        "class Reg:\n    def save(self): return 'Reg'\n    def field(value: T) -> T: return value\n"
        "    store = field(Store())\n    def run(self): return self.store.save()\n"
    )
    held: dict = {}
    exec(text, held)
    assert held["Reg"]().run() == "Store"
    assert graph({"a.py": text}).callers("a.py::Reg.save") == ()
