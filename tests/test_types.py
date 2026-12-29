"""The class a use's object is of, read only from what the code itself declares (codegraph 0.5.0, item 1, amb #1214,
#1215, #1223-#1226): a local's, from the bindings that may reach the use, never from one a later binding replaced."""

from __future__ import annotations

import sys
import types
from textwrap import indent

import pytest
from conftest import graph

from codegraph import Graph, diff

BILLING = "class Billing:\n    def charge(self, n):\n        return n\n"
CHARGE = "shop/billing.py::Billing.charge"
OTHER = "shop/use.py::Other.charge"


def calling(g: Graph, symbol: str = CHARGE) -> list[tuple[str, int]]:
    """The call sites that may run `symbol`, each `(path, line)`."""
    return sorted({(one.path, one.line) for one in g.callers(symbol, tests=True)})


def shop(use: str) -> Graph:
    """`use` in shop/use.py, beside shop/billing.py's `Billing`."""
    return graph({"shop/__init__.py": "", "shop/billing.py": BILLING, "shop/use.py": use})


SHAPES = """from shop.billing import Billing


def before(others):
    for bill in others:
        pass
    bill = Billing()
    return bill.charge(11)


def typed(bill: Billing, others):
    bill.charge(12)
    for bill in others:
        bill.charge(14)


def pairs(others):
    bill = Billing()
    bill.charge(13)
    for i, bill in enumerate(others):
        bill.charge(15)
"""


def test_a_local_is_typed_only_by_the_bindings_that_may_reach_its_use() -> None:
    """adk-review's shapes (its tests/test_measures.py, `TestCallsIntoAChangedMethod`; amb #1223): a parameter
    declared `Billing` that a loop rebinds typed the loop's `bill` too, so line 14 was a caller; and a name bound
    once by a constructor and once by a loop was typed nowhere, so lines 8 and 13 were none. Only the bindings that
    may reach a use type it (amb #1226)."""
    assert calling(shop(SHAPES)) == [("shop/use.py", 8), ("shop/use.py", 12), ("shop/use.py", 19)]


@pytest.mark.parametrize(
    "rebinding",
    [
        "for bill in others:\n        pass",
        "for i, bill in enumerate(others):\n        pass",
        "with others as bill:\n        pass",
        "bill = others",
        "bill, n = others",
        "bill += 1",
        "try:\n        pass\n    except Exception as bill:\n        pass",
        "match others:\n        case [bill]:\n            pass",
        "del bill",
        "import bill",
        "def bill():\n        pass",
        "class bill:\n        pass",
        "if (bill := others):\n        pass",
    ],
)
def test_a_declared_parameter_bound_again_types_no_use_the_new_binding_reaches(rebinding: str) -> None:
    """Each way a function binds a name ends what the parameter's declaration says of it (amb #1226): a call after
    it is no caller of `Billing.charge`, the call before it still is."""
    g = shop(
        f"from shop.billing import Billing\ndef f(bill: Billing, others):\n    bill.charge(1)\n    {rebinding}\n"
        "    bill.charge(2)\n"
    )
    assert calling(g) == [("shop/use.py", 3)]


@pytest.mark.parametrize(
    ("body", "reached"),
    [
        ("for bill in others:\n        pass\n    bill.charge(1)", ("unresolved", "")),
        ("if others:\n        bill = Other()\n    bill.charge(1)", ("ambiguous", (CHARGE, OTHER))),
        (
            "if others:\n        bill = Other()\n    else:\n        bill = Billing()\n    bill.charge(1)",
            ("ambiguous", (CHARGE, OTHER)),
        ),
        ("if others:\n        bill = Billing()\n    bill.charge(1)", ("local", CHARGE)),
        ("if others:\n        return\n    else:\n        bill = Other()\n    bill.charge(1)", ("local", OTHER)),
        ("if others:\n        bill = Other()\n        return\n    bill.charge(1)", ("local", CHARGE)),
        (
            "try:\n        others()\n    except Exception:\n        bill = Other()\n    bill.charge(1)",
            ("ambiguous", (CHARGE, OTHER)),
        ),
        ("try:\n        others()\n    except Exception:\n        pass\n    bill.charge(1)", ("local", CHARGE)),
        ("try:\n        bill = Other()\n    finally:\n        pass\n    bill.charge(1)", ("local", OTHER)),
        ("while others:\n        bill.charge(1)\n        bill = Other()", ("ambiguous", (CHARGE, OTHER))),
        ("while others:\n        bill.charge(1)\n        if (bill := others):\n            pass", ("unresolved", "")),
        (
            "for one in others:\n        bill = Other()\n        break\n    bill.charge(1)",
            ("ambiguous", (CHARGE, OTHER)),
        ),
        ("for one in others:\n        bill.charge(1)\n        bill = Billing()", ("local", CHARGE)),
        (
            "for one in others:\n        try:\n            break\n        finally:\n            bill = Other()\n"
            "    bill.charge(1)",
            ("ambiguous", (CHARGE, OTHER)),
        ),
        (
            "bill = Other()\n    with others:\n        bill = Billing()\n    bill.charge(1)",
            ("ambiguous", (CHARGE, OTHER)),
        ),
        ("[bill.charge(1) for one in others if (bill := one)]", ("unresolved", "")),
    ],
    ids=[
        "after a loop with no rebinding",
        "after an if without else that rebinds",
        "after an if whose branches bind two classes",
        "after an if that binds the same class again",
        "after an if whose returning branch leaves only the else",
        "after an if whose rebinding branch returns",
        "after a try whose handler rebinds",
        "after a try whose handler does not rebind",
        "after a try whose body rebinds",
        "in a loop that rebinds after the use",
        "in a loop whose walrus rebinds after the use",
        "after a loop whose break follows a rebinding",
        "in a loop that binds the same class again",
        "after a loop whose break passes a finally that rebinds",
        "after a with whose context manager may swallow an exception",
        "in a comprehension whose condition rebinds before its element runs",
    ],
)
def test_a_use_where_two_bindings_may_reach_is_typed_only_where_both_give_one_class(
    body: str, reached: tuple[str, str | tuple[str, ...]]
) -> None:
    """Every binding that may reach a use must give the same declared class for the use to be of it (amb #1226): the
    parameter's, and the branch's, the loop's, the handler's; a branch that returns, or a loop's break, passes its own
    on; an exception may leave a try's body, or a `with`'s whose context manager swallows it, at any line. Where each
    gives a declared class but two are given, the call is ambiguous between their methods (adk-review's ask, amb
    #1234); where one gives none, it is unresolved."""
    g = shop(
        f"from shop.billing import Billing\nclass Other:\n    def charge(self, n):\n        pass\n"
        f"def f(bill: Billing, others):\n    {body}\n"
    )
    (call,) = [one for one in g.uses if one.name == "bill.charge" and one.kind == "call"]
    assert (call.status, call.candidates or call.symbol) == reached


def test_a_name_an_inner_function_binds_nonlocal_is_typed_by_no_binding() -> None:
    """A `nonlocal` name is not the function's alone: the inner function may bind it again whenever it is called, so
    no binding the function makes types it (amb #1226). A closure's read, any binding may reach: only one that all
    give the same class types it."""
    g = shop(
        "from shop.billing import Billing\n"
        "def shared():\n"
        "    bill = Billing()\n"
        "    def again():\n"
        "        nonlocal bill\n"
        "        bill = None\n"
        "    again()\n"
        "    bill.charge(1)\n"
        "def closed():\n"
        "    bill = Billing()\n"
        "    def read():\n"
        "        return bill.charge(2)\n"
        "    bill = Billing()\n"
        "    return read\n"
        "def changed(others):\n"
        "    bill = Billing()\n"
        "    def read():\n"
        "        return bill.charge(3)\n"
        "    bill = others\n"
        "    return read\n"
    )
    assert calling(g) == [("shop/use.py", 12)]


def test_a_use_in_a_comprehension_or_a_decorator_is_read_where_it_runs() -> None:
    """A comprehension's first iterable, its conditions and its element, and a nested definition's decorators and
    defaults, run where they stand: the bindings that reach them there type them; a comprehension's own target is
    its own name, never the function's."""
    g = shop(
        "from shop.billing import Billing\n"
        "def f(others):\n"
        "    bill = Billing()\n"
        "    [bill.charge(1) for one in others]\n"
        "    [bill.charge(2) for bill in others]\n"
        "    @bill.charge\n"
        "    def g(n=bill.charge(3)):\n"
        "        pass\n"
        "    bill = others\n"
        "    [bill.charge(4) for one in others]\n"
    )
    assert calling(g) == [("shop/use.py", 4), ("shop/use.py", 6), ("shop/use.py", 7)]


def test_a_declaration_with_no_value_binds_nothing() -> None:
    """`bill: Billing` with no value binds nothing as Python runs it: the value that reaches the use is what types it,
    as a parameter's declaration types none past a binding (amb #1226). A parameter declared `Billing | None` and bound
    to a new `Billing` where it is None gives one class."""
    g = shop(
        "from shop.billing import Billing\n"
        "def declared(others):\n"
        "    bill: Billing\n"
        "    bill = others\n"
        "    bill.charge(1)\n"
        "def assigned(others):\n"
        "    bill: Billing = others\n"
        "    bill.charge(2)\n"
        "def defaulted(bill: Billing | None = None):\n"
        "    if bill is None:\n"
        "        bill = Billing()\n"
        "    bill.charge(3)\n"
    )
    assert calling(g) == [("shop/use.py", 8), ("shop/use.py", 12)]


def test_a_function_read_for_its_bindings_reads_every_kind_of_statement() -> None:
    """The standard library's tempfile.py: a `global` statement, whose names are strings, stopped the reading."""
    g = shop(
        "from shop.billing import Billing\n"
        "COUNT = 0\n"
        "def f(others):\n"
        "    global COUNT\n"
        "    bill = Billing()\n"
        "    assert bill.charge(1), bill\n"
        "    del others[0], COUNT\n"
        "    async def g():\n"
        "        async with others as one:\n"
        "            async for two in one:\n"
        "                await two\n"
        "    type Alias = list[int]\n"
        "    raise ValueError(bill.charge(2))\n"
        "    bill = others\n"
    )
    assert calling(g) == [("shop/use.py", 6), ("shop/use.py", 13)]


CHECKOUT = """from shop.billing import Billing


def pay(cents):
    bill = Billing()
    return bill.charge(cents)


def quick(cents):
    return Billing().charge(cents)


class Cart:
    def __init__(self):
        self.billing = Billing()

    def close(self, cents):
        return self.billing.charge(cents)


def unknown(thing):
    return thing.charge(1)
"""


def test_an_attribute_every_method_sets_to_one_class_types_its_method_s_call() -> None:
    """adk-review's shapes (amb #1223): `self.billing = Billing()` in `__init__`, the one method that sets it, types
    `self.billing.charge` in `close` (line 18), beside a constructor's local and object; an untyped parameter's call is
    none. The attribute is still read where it is passed (`self.billing`)."""
    g = graph({"shop/__init__.py": "", "shop/billing.py": BILLING, "shop/checkout.py": CHECKOUT})
    assert calling(g) == [("shop/checkout.py", 6), ("shop/checkout.py", 10), ("shop/checkout.py", 18)]
    (read,) = [one for one in g.uses if one.symbol == "shop/checkout.py::Cart.billing"]
    assert (read.line, read.name, read.kind, read.user) == (18, "self.billing", "read", "Cart.close")


@pytest.mark.parametrize(
    ("holder", "called"),
    [
        ("class Cart:\n    billing: Billing\n", True),
        ("from dataclasses import dataclass, field\n@dataclass\nclass Cart:\n    billing: Billing = field()\n", True),
        ("class Cart:\n    billing: 'Billing | None' = None\n", True),
        ("class Cart:\n    def __init__(self, billing: Billing):\n        self.billing = billing\n", True),
        (
            "class Cart:\n    def __init__(self):\n        self.billing = None\n    def open(self):\n"
            "        self.billing = Billing()\n",
            True,
        ),
        (
            "class Cart:\n    def __init__(self):\n        self.billing = Billing()\n    def reset(self):\n"
            "        self.billing = Other()\n",
            False,
        ),
        ("class Cart:\n    billing: Billing\n    def reset(self):\n        self.billing = Other()\n", False),
        ("class Cart:\n    def __init__(self, billing):\n        self.billing = billing\n", False),
        ("class Cart:\n    def __init__(self):\n        self.billing = make()\n", True),
        (
            "def other():\n    return MADE[0]\nclass Cart:\n    def __init__(self):\n        self.billing = other()\n",
            False,
        ),
        ("class Cart:\n    def __init__(self):\n        self.billing, self.n = Billing(), 1\n", True),
        ("class Cart:\n    def __init__(self, many):\n        self.billing, self.n = many\n", False),
        ("class Cart:\n    def __init__(self, many):\n        for self.billing in many:\n            pass\n", False),
        (
            "class Base:\n    def reset(self):\n        self.billing = Other()\nclass Cart(Base):\n"
            "    def __init__(self):\n        self.billing = Billing()\n",
            False,
        ),
        (
            "class Cart:\n    def __init__(self):\n        self.billing = Billing()\nclass Sub(Cart):\n"
            "    def __init__(self):\n        self.billing = Other()\n",
            False,
        ),
    ],
    ids=[
        "a class body's annotation",
        "a dataclass field",
        "a class body's string annotation of one class or None",
        "a declared parameter set on the object",
        "None, then one class",
        "two classes in two methods",
        "an annotation and another class",
        "an untyped parameter set on the object",
        "an undeclared function's result of one class",
        "a function's result of no class read here",
        "a tuple given a display, each part its element",
        "a tuple unpacked from a value no display",
        "a loop's target",
        "another class a base's method sets",
        "another class a subclass's method sets",
    ],
)
def test_an_attribute_s_class_is_read_only_where_every_assignment_and_declaration_gives_it(
    holder: str, called: bool
) -> None:
    """A class body's annotation, a dataclass field, or every assignment to `self.x` in the methods of the class, of
    the classes above it, and of those below it (its object may be one of theirs) gives the class of `obj.x`; two
    classes, or a value of no class read here, give none (codegraph 0.5.0, item 1: exactly one class, or none). None
    is no class: a call on it raises. A function's undeclared result of one class gives it (the owner's approval of
    2026-12-17)."""
    g = shop(
        "from shop.billing import Billing\nclass Other:\n    def charge(self, n):\n        pass\ndef make():\n"
        f"    return Billing()\n{holder}def use(cart: Cart):\n    cart.billing.charge(1)\n"
    )
    assert bool(calling(g)) is called


def test_a_constructor_s_object_of_a_class_whose_new_is_defined_here_may_be_a_subclass_s() -> None:
    """A hand check of item 1 (codegraph 0.5.0): anyio's `Event()` runs `Event.__new__`, which returns its backend's
    subclass, so `Event.set` is not what runs; its call dispatches to each override (CPython 3.14, anyio 4)."""
    g = shop(
        "class Event:\n    def __new__(cls):\n        return Backend.__new__(Backend)\n"
        "    def set(self):\n        pass\n"
        "class Backend(Event):\n    def set(self):\n        pass\n"
        "class Holder:\n    def __init__(self):\n        self.event = Event()\n    def go(self):\n"
        "        self.event.set()\n"
        "def made():\n    event = Event()\n    event.set()\n"
    )
    assert sorted(one.user for one in g.callers("shop/use.py::Backend.set")) == ["Holder.go", "made"]


@pytest.mark.parametrize(
    ("code", "called"),
    [
        ("def make() -> Billing:\n    return Billing()\ndef use():\n    make().charge(1)\n", True),
        ("def make() -> Billing:\n    return Billing()\ndef use():\n    bill = make()\n    bill.charge(1)\n", True),
        ("def make() -> 'Billing':\n    return Billing()\ndef use():\n    make().charge(1)\n", True),
        ("def make() -> Billing | None:\n    return None\ndef use():\n    make().charge(1)\n", True),
        (
            "from typing import Optional\ndef make() -> Optional[Billing]:\n    return None\ndef use():\n"
            "    make().charge(1)\n",
            True,
        ),
        (
            "class Shop:\n    def bill(self) -> Billing:\n        return Billing()\n    def use(self):\n"
            "        self.bill().charge(1)\n",
            True,
        ),
        (
            "class Shop:\n    def bill(self) -> Billing:\n        return Billing()\ndef use(shop: Shop):\n"
            "    shop.bill().charge(1)\n",
            False,
        ),
        (
            "class Shop:\n    def __init__(self):\n        self.billing = make()\n    def use(self):\n"
            "        self.billing.charge(1)\ndef make() -> Billing:\n    return Billing()\n",
            True,
        ),
        ("def make():\n    return Billing()\ndef use():\n    make().charge(1)\n", True),
        ("def make() -> list[Billing]:\n    return []\ndef use():\n    make().charge(1)\n", False),
        ("def make() -> Billing | Other:\n    return Billing()\ndef use():\n    make().charge(1)\n", False),
        ("def use(flag):\n    bill = None\n    if flag:\n        bill = Billing()\n    bill.charge(1)\n", True),
        ("def use(flag):\n    bill = None\n    if flag:\n        bill = Other()\n    bill.charge(1)\n", False),
    ],
    ids=[
        "a function's declared return, called at once",
        "a function's declared return, bound to a local",
        "a string annotation",
        "one class or None",
        "Optional",
        "a method called on its own object",
        "a method called on a declared parameter's object, not read",
        "an attribute set to a function's declared return",
        "no annotation, every return of one class",
        "a list",
        "a union of two classes",
        "a local bound to None, then to one class",
        "a local bound to None, then to another class",
    ],
)
def test_a_function_s_declared_return_types_the_object_its_call_gives(code: str, called: bool) -> None:
    """codegraph 0.5.0, item 1: `-> Billing` (or `"Billing"`, `Billing | None`, `Optional[Billing]`) types the object
    `make()` gives, a subclass's object maybe; a container or two classes give none, and no annotation what every
    `return` gives (the owner's approval of 2026-12-17: `test_undeclared_returns.py`). A local bound to
    None, as a declared Optional is, is no other class: a call on None raises. A method on a declared parameter's object
    (`shop.bill()`) is not read: a call's result on an object is no name `_type` reads (a limit)."""
    g = shop(f"from shop.billing import Billing\nclass Other:\n    def charge(self, n):\n        pass\n{code}")
    assert bool(calling(g)) is called


MAKERS = """class A:
    def go(self): return "A"
class B:
    def go(self): return "B"
class Box[T](B):
    pass
"""
#: A module's function defined several times, what CPython 3.14 runs for `make(1).go()`, and what codegraph says of it:
#: a class only where every definition whose return counts gives it.
SEVERAL = {
    "an overload whose return is not read": (
        "@overload\ndef make(a: None) -> A: ...\n@overload\ndef make(a: int) -> Box[int]: ...\n"
        "def make(a=None) -> Box[int]:\n    return Box()\n",
        "B",
        None,
    ),
    "a definition again, its return not read": (
        "def make(a) -> A: return A()\ndef make(a) -> Box[int]: return Box()\n",
        "B",
        None,
    ),
    "a definition again, with no annotation": ("def make(a) -> A: return A()\ndef make(a): return B()\n", "B", None),
    "one on each branch, one not read": (
        "if len('ab') == 1:\n    def make(a) -> A: return A()\nelse:\n    def make(a) -> Box[int]: return Box()\n",
        "B",
        None,
    ),
    "overloads that agree, the last one saying nothing": (
        "@overload\ndef make(a: None) -> A: ...\n@overload\ndef make(a: int) -> A: ...\ndef make(a=None): return A()\n",
        "A",
        "m.py::A.go",
    ),
    "a fallback that returns None": (
        "try:\n    import json\n    def make(a) -> A: return A()\n"
        "except ImportError:\n    def make(a) -> None: return None\n",
        "A",
        "m.py::A.go",
    ),
    "assigned another function": (
        "def other(a) -> B: return B()\ndef make(a) -> A: return A()\nmake = other\n",
        "B",
        None,
    ),
    "defined twice, then assigned": (
        "def other(a) -> B: return B()\ndef make(a) -> A: return A()\ndef make(a) -> A: return A()\nmake = other\n",
        "B",
        None,
    ),
    "assigned under a condition": (
        "def other(a) -> B: return B()\ndef make(a) -> A: return A()\nif len('ab') == 2:\n    make = other\n",
        "B",
        None,
    ),
    "assigned by a function's `global`": (
        "def other(a) -> B: return B()\ndef make(a) -> A: return A()\n"
        "def turn():\n    global make\n    make = other\nturn()\n",
        "B",
        None,
    ),
    "overloads under a condition, the last one saying nothing": (
        "if len('ab') == 2:\n    @overload\n    def make(a: None) -> A: ...\n    @overload\n"
        "    def make(a: int) -> A: ...\n    def make(a=None): return A()\n",
        "A",
        "m.py::A.go",
    ),
    "one for a type checker alone, the one that runs saying nothing": (
        "if TYPE_CHECKING:\n    def make(a) -> A: ...\nelse:\n    def make(*a): return A()\n",
        "A",
        "m.py::A.go",
    ),
    "one for a type checker alone, the one that runs declared another": (
        "if TYPE_CHECKING:\n    def make(a) -> A: ...\nelse:\n    def make(*a) -> B: return B()\n",
        "B",
        None,
    ),
    "assigned itself, cached, a limit": (
        "from functools import cache\ndef make(a) -> A: return A()\nmake = cache(make)\n",
        "A",
        None,
    ),
}


@pytest.mark.parametrize(("code", "runs", "said"), SEVERAL.values(), ids=SEVERAL)
def test_a_function_defined_several_times_gives_a_class_only_where_each_definition_that_counts_does(
    code: str, runs: str, said: str | None
) -> None:
    """An earlier definition's return was kept where a later one's was not read, so a call was sure of a class Python
    never made (found by comparing the graph with the calls that ran in click's tests, 2026-12-25:
    `convert_type(dict).convert` read `StringParamType.convert`, where `FuncParamType.convert` ran); and so was one's
    whose name an assignment binds after it (the simplify pass of 0.5.6)."""
    text = f"from typing import TYPE_CHECKING, overload\n{MAKERS}{code}\ndef use():\n    return make(1).go()\n"
    ran: dict = {}
    exec(compile(text, "m.py", "exec"), ran)
    assert ran["use"]() == runs
    (call,) = [one for one in graph({"m.py": text}).uses if one.name == "make().go"]
    assert (call.symbol or None, call.status) == (said, "local" if said else "unresolved")


#: What binds a method's name again in its class body, after its definition, and what CPython 3.14 runs.
REBOUND = {
    "a definition with no annotation": "    def make(self): return B()\n",
    "an import": "    from other import make\n",
    "a loop": "    for make in [other]: pass\n",
    "a with": "    with nullcontext(other) as make: pass\n",
    "an import under a condition": "    if A:\n        def make(self) -> A: return A()\n"
    "        from other import make\n",
}


@pytest.mark.parametrize("again", REBOUND.values(), ids=REBOUND)
def test_a_method_s_name_bound_again_in_its_class_body_leaves_its_call_of_no_class(
    again: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A finding the reviews of 0.5.6 held back as older than the change: the first definition's class was kept."""
    text = f"from contextlib import nullcontext\n{MAKERS}def other(self): return B()\n"
    text += f"class Shop:\n    def make(self) -> A: return A()\n{again}    def run(self): return self.make().go()\n"
    held = types.ModuleType("other")
    ran: dict = {}
    exec(f"{MAKERS}def make(self): return B()\n", held.__dict__)
    monkeypatch.setitem(sys.modules, "other", held)
    exec(compile(text, "m.py", "exec"), ran)
    assert ran["Shop"]().run() == "B"
    assert [one.status for one in graph({"m.py": text}).uses if one.name == "self.make().go"] == ["unresolved"]


#: What takes the name `make` away: a statement of its own, or Python as an exception's handler ends (0.5.8).
AWAY = {"a del": "del make\n", "an exception's name": "try: raise ValueError\nexcept ValueError as make: pass\n"}


@pytest.mark.parametrize("away", AWAY.values(), ids=AWAY)
def test_a_method_deleted_and_defined_again_gives_what_its_definitions_give(away: str) -> None:
    make = "    def make(self) -> A: return A()\n"
    text = f"{MAKERS}class Shop:\n{make}{indent(away, '    ')}{make}    def run(self): return self.make().go()\n"
    ran: dict = {}
    exec(compile(text, "m.py", "exec"), ran)
    assert ran["Shop"]().run() == "A"
    assert [one.symbol for one in graph({"m.py": text}).uses if one.name == "self.make().go"] == ["m.py::A.go"]


@pytest.mark.parametrize("away", AWAY.values(), ids=AWAY)
def test_a_function_deleted_once_it_ran_keeps_the_class_it_gave(away: str) -> None:
    """0.5.6 read a `del` as binding the name to another value, so a call before it was of no class."""
    text = f"{MAKERS}def make() -> A: return A()\nran = make().go()\n{away}"
    ran: dict = {}
    exec(compile(text, "m.py", "exec"), ran)
    assert ran["ran"] == "A"
    assert [one.symbol for one in graph({"m.py": text}).uses if one.name == "make().go"] == ["m.py::A.go"]


def test_an_import_over_two_lines_in_a_function_binds_its_package_once() -> None:
    """`import p.a, \\` and `p.b` on the next line, one statement: 0.5.6 gives each name its own line, and read the two
    as two bindings that may differ, so an object made through `p` was of no class. Two statements still are two."""
    files = {
        "p/__init__.py": "",
        "p/a.py": "class Repo:\n    def save(self): pass\n",
        "p/b.py": "",
        "m.py": "def use():\n    import p.a, \\\n        p.b\n    r = p.a.Repo()\n    r.save()\n",
    }
    assert [one.symbol for one in graph(files).uses if one.name == "r.save"] == ["p/a.py::Repo.save"]


def test_an_import_that_binds_one_name_twice_binds_the_last() -> None:
    text = f"{MAKERS}def use():\n    from m import A as n, \\\n        B as n\n    r = n()\n    return r.go()\n"
    held = types.ModuleType("m")
    exec(
        compile(text.replace("from m import A as n, \\\n        B as n", "n = A; n = B"), "m.py", "exec"), held.__dict__
    )
    assert held.use() == "B"
    assert [one.symbol for one in graph({"m.py": text}).uses if one.name == "r.go"] == ["m.py::B.go"]


def test_a_return_declared_self_is_the_class_the_method_is_called_on_or_a_subclass_s() -> None:
    """`-> Self` (typing's) types the object as the method's class, a subclass's maybe, so `Sub.create()` runs
    `Sub.charge` through the dispatch: codegraph 0.5.0, item 1."""
    g = shop(
        "from typing import Self\n"
        "class Bill:\n    @classmethod\n    def create(cls) -> Self:\n        return cls()\n"
        "    def charge(self, n):\n        pass\n"
        "class Sub(Bill):\n    def charge(self, n):\n        pass\n"
        "def use():\n    Bill.create().charge(1)\n    Sub.create().charge(2)\n"
    )
    assert ("shop/use.py", 12) in calling(g, "shop/use.py::Bill.charge")
    assert ("shop/use.py", 13) in calling(g, "shop/use.py::Sub.charge")


STORE = "class Store:\n    def save(self):\n        pass\n"


def fixtures(conftest: str, test: str) -> Graph:
    """`conftest` in tests/conftest.py and `test` in tests/test_store.py, beside app/store.py's `Store`."""
    return graph(
        {
            "app/__init__.py": "",
            "app/store.py": STORE,
            "tests/conftest.py": f"import pytest\nfrom collections.abc import Generator, Iterator\n"
            f"from app.store import Store\n{conftest}",
            "tests/test_store.py": test,
        }
    )


@pytest.mark.parametrize(
    "again", ["{0} = other\n", "if len('ab') == 2:\n    {0} = other\n"], ids=["plain", "a condition"]
)
def test_a_fixture_whose_name_is_bound_again_gives_a_test_no_class(again: str) -> None:
    """pytest 9.2 passes `other`'s value to a test asking for `box`, as `box` is `other` once the module has run: the
    first definition's class was kept (a finding the reviews of 0.5.6 held back as older than the change)."""
    text = f"import pytest\n{MAKERS}@pytest.fixture\ndef box() -> A: return A()\n@pytest.fixture\ndef other() -> B:\n"
    text += f"    return B()\n{again.format('box')}def test_x(box):\n    assert box.go() == 'B'\n"
    assert [one.status for one in graph({"test_a.py": text}).uses if one.name == "box.go"] == ["unresolved"]


@pytest.mark.parametrize(
    ("conftest", "called"),
    [
        ("@pytest.fixture\ndef store() -> Store:\n    return Store()\n", True),
        ("@pytest.fixture\ndef store() -> Iterator[Store]:\n    yield Store()\n", True),
        ("@pytest.fixture\ndef store() -> Generator[Store, None, None]:\n    yield Store()\n", True),
        ("@pytest.fixture\ndef store():\n    return Store()\n", True),
        ("@pytest.fixture\ndef store() -> Iterator[Store]:\n    return iter([Store()])\n", False),
        (
            "@pytest.fixture\ndef made() -> Store:\n    return Store()\n@pytest.fixture\ndef store(made):\n"
            "    return made\n",
            False,
        ),
    ],
    ids=[
        "a fixture's declared return",
        "a yield fixture's Iterator",
        "a yield fixture's Generator",
        "no annotation, a return of one class",
        "an Iterator returned, not yielded",
        "a fixture returning another's value, unannotated",
    ],
)
def test_a_fixture_s_declared_return_types_the_parameter_that_requests_it(conftest: str, called: bool) -> None:
    """codegraph 0.5.0, item 1: pytest passes a test the value its fixture returns, or yields; the fixture's annotation
    declares it (`-> Store`, `-> Iterator[Store]` or `Generator[Store, ...]` where it yields), or with no annotation
    what it returns (the owner's approval of 2026-12-17), so `store.save()` in the test reaches `Store.save` (pytest
    9.2's `--fixtures-per-test` answers the request). A fixture returning another's value, a parameter, gives none."""
    g = fixtures(conftest, "def test_save(store):\n    store.save()\n")
    assert bool(g.callers("app/store.py::Store.save", tests=True)) is called


def test_a_parameter_named_like_a_fixture_is_typed_only_where_pytest_passes_the_fixture() -> None:
    """Ordinary code's parameter of a fixture's name requests nothing, nor a lambda's in a test, nor a test module's
    own fixture of the name answers another class (the nearest fixture answers, as pytest 9.2 resolves it)."""
    g = fixtures(
        "@pytest.fixture\ndef store() -> Store:\n    return Store()\n",
        "from app.store import Store\nclass Other:\n    def save(self):\n        pass\n"
        "def helper(store):\n    store.save()\n"
        "def test_lambda(store):\n    (lambda store: store.save())(Other())\n"
        "class TestOwn:\n    @pytest.fixture\n    def store(self) -> Other:\n        return Other()\n"
        "    def test_own(self, store):\n        store.save()\n"
        "import pytest\n",
    )
    assert g.callers("app/store.py::Store.save", tests=True) == ()
    assert [one.user for one in g.callers("tests/test_store.py::Other.save", tests=True)] == ["TestOwn.test_own"]


def test_a_request_of_pytest_s_own_fixture_is_pytest_s_object_outside_the_repository() -> None:
    """`capsys.readouterr()` runs pytest's code: a request no fixture here answers, of a fixture pytest holds itself
    (`PYTEST_FIXTURES`), is an object outside the repository (codegraph 0.5.0, item 1); one of another name may be a
    plugin's or one `pytest_plugins` names here, which are not read, and stays unresolved."""
    g = fixtures("", "def test_out(capsys, other):\n    capsys.readouterr()\n    other.readouterr()\n")
    found = sorted((one.name, one.status) for one in g.uses if one.kind == "call")
    assert found == [("capsys.readouterr", "external"), ("other.readouterr", "unresolved")]


def test_a_generator_s_or_a_coroutine_s_call_gives_no_declared_return_class() -> None:
    """A hand check of item 1 (codegraph 0.5.0): a function that yields gives a generator when called, and an `async
    def` a coroutine, whatever its annotation says, so neither types what its call gives (CPython 3.14)."""
    g = shop(
        "from shop.billing import Billing\ndef gen() -> Billing:\n    yield Billing()\n"
        "async def coro() -> Billing:\n    return Billing()\ndef use():\n    gen().charge(1)\n    coro().charge(2)\n"
    )
    assert calling(g) == []


ENGINE = "class Engine:\n    def start(self):\n        pass\n"


@pytest.mark.parametrize(
    ("module", "called"),
    [
        ("ENGINE = Engine()\n", True),
        ("ENGINE: Engine = Engine()\n", True),
        ("ENGINE = Engine()\nENGINE = Engine()\n", False),
        ("ENGINE = Engine()\ndef reset():\n    global ENGINE\n    ENGINE = None\n", False),
        ("ENGINE = Engine()\nfrom os.path import *\n", False),
        ("import sys\nif sys.argv:\n    ENGINE = Engine()\n", False),
        ("try:\n    ENGINE = Engine()\nexcept Exception:\n    ENGINE = None\n", False),
        ("import app.engine as made\nENGINE = made.Engine()\n", False),
        ("class Engine(Engine):\n    pass\nENGINE = Engine()\n", False),
        ("ENGINE = Engine()\ndel ENGINE\n", False),
    ],
    ids=[
        "one constructor's object at the top",
        "annotated",
        "bound twice",
        "bound again by a function's global",
        "a star import after it",
        "under a condition",
        "in a try",
        "a dotted constructor",
        "a constructor bound twice",
        "deleted",
    ],
)
def test_a_module_s_object_made_once_at_its_top_types_its_name_there_and_through_imports(
    module: str, called: bool
) -> None:
    """codegraph 0.5.0, item 1, as Graphify guards it: `ENGINE = Engine()` at a module's top, the constructor a bare
    name bound once, the name bound once there, no `global` rebinding it, no star import that may, and not under a
    condition, types `ENGINE` in the module and through each import of it."""
    g = graph(
        {
            "app/__init__.py": "",
            "app/engine.py": ENGINE,
            "app/run.py": f"from app.engine import Engine\n{module}def here():\n    ENGINE.start()\n",
            "app/other.py": "from app.run import ENGINE\nimport app.run\n"
            "def there():\n    ENGINE.start()\n    app.run.ENGINE.start()\n",
        }
    )
    users = sorted(one.user_id for one in g.callers("app/engine.py::Engine.start"))
    assert users == (["app/other.py::there", "app/other.py::there", "app/run.py::here"] if called else [])


def test_a_value_of_a_class_outside_the_repository_reaches_outside() -> None:
    """A hand check of item 1 (codegraph 0.5.0): an attribute every method sets to an outside class's object, and a
    module's object one made, call outside code: their calls are `external`, never unresolved."""
    g = shop(
        "from fastapi import FastAPI\nAPP = FastAPI()\nclass Holder:\n    def __init__(self):\n"
        "        self.app = FastAPI()\n    def go(self):\n        self.app.get('/')\ndef top():\n    APP.get('/')\n"
    )
    assert sorted((one.name, one.status) for one in g.uses if one.kind == "call" and one.name.endswith("get")) == [
        ("APP.get", "external"),
        ("self.app.get", "external"),
    ]


@pytest.mark.parametrize(
    ("code", "called"),
    [
        ("def use(bills: list[Billing]):\n    for bill in bills:\n        bill.charge(1)\n", True),
        (
            "from collections.abc import Sequence\ndef use(bills: Sequence[Billing]):\n    for bill in bills:\n"
            "        bill.charge(1)\n",
            True,
        ),
        (
            "from collections.abc import Iterable\ndef use(bills: Iterable[Billing] | None):\n    for bill in bills:\n"
            "        bill.charge(1)\n",
            True,
        ),
        ("def use(bills: set[Billing]):\n    for bill in bills:\n        bill.charge(1)\n", True),
        ("def use(bills: tuple[Billing, ...]):\n    for bill in bills:\n        bill.charge(1)\n", True),
        ("def use(bills: dict[Billing, int]):\n    for bill in bills:\n        bill.charge(1)\n", True),
        ("def use(bills: dict[str, Billing]):\n    for bill in bills.values():\n        bill.charge(1)\n", True),
        ("def use(bills: dict[str, Billing]):\n    for name, bill in bills.items():\n        bill.charge(1)\n", True),
        ("def use():\n    bills: list[Billing] = []\n    for bill in bills:\n        bill.charge(1)\n", True),
        ("def use(bills: dict[str, Billing]):\n    for bill in bills:\n        bill.charge(1)\n", False),
        ("def use(bills: tuple[Billing, Other]):\n    for bill in bills:\n        bill.charge(1)\n", False),
        ("def use(bills: list[Billing | Other]):\n    for bill in bills:\n        bill.charge(1)\n", False),
        ("def use(bills):\n    for bill in bills:\n        bill.charge(1)\n", False),
        (
            "def use(bills: list[Billing], others):\n    bills = others\n    for bill in bills:\n"
            "        bill.charge(1)\n",
            False,
        ),
        (
            "def use(bills: list[Billing]):\n    for bill in bills:\n        pass\n    bill = Other()\n"
            "    bill.charge(1)\n",
            False,
        ),
    ],
    ids=[
        "a list",
        "a Sequence",
        "an Iterable or None",
        "a set",
        "a tuple of one class",
        "a dict's keys",
        "a dict's values",
        "a dict's items",
        "a declared local",
        "a dict's keys of another class",
        "a tuple of two classes",
        "a list of two classes",
        "an undeclared iterable",
        "an iterable bound again",
        "a loop's target bound again after it",
    ],
)
def test_a_loop_over_a_declared_container_types_its_target(code: str, called: bool) -> None:
    """codegraph 0.5.0, item 1: `for x in xs` where `xs` is declared `list[T]`, `Sequence[T]`, `Iterable[T]`, `set[T]`,
    `tuple[T, ...]` or `dict[K, V]` (its keys; `.values()`, `.items()` too) gives `x` the class `T`, a subclass's object
    maybe; where the bindings that reach the loop give another, two classes or none, it has none."""
    g = shop(f"from shop.billing import Billing\nclass Other:\n    def charge(self, n):\n        pass\n{code}")
    assert bool(calling(g)) is called


@pytest.mark.parametrize(
    ("code", "called"),
    [
        (
            "class Session:\n    def __enter__(self) -> Billing:\n        return Billing()\n"
            "    def __exit__(self, *args):\n        pass\ndef use():\n    with Session() as bill:\n"
            "        bill.charge(1)\n",
            True,
        ),
        (
            "from typing import Self\nclass Session(Billing):\n    def __enter__(self) -> Self:\n        return self\n"
            "    def __exit__(self, *args):\n        pass\ndef use(made: Session):\n    with made as bill:\n"
            "        bill.charge(1)\n",
            True,
        ),
        (
            "class Session:\n    def __enter__(self):\n        return Billing()\n"
            "    def __exit__(self, *args):\n        pass\ndef use():\n    with Session() as bill:\n"
            "        bill.charge(1)\n",
            False,
        ),
        ("def use(path):\n    with open(path) as bill:\n        bill.charge(1)\n", False),
        (
            "class Session:\n    def __enter__(self) -> Billing:\n        return Billing()\n"
            "    def __exit__(self, *args):\n        pass\n    async def __aenter__(self):\n        return None\n"
            "    async def __aexit__(self, *args):\n        pass\nasync def use():\n    async with Session() as bill:\n"
            "        bill.charge(1)\n",
            False,
        ),
    ],
    ids=[
        "a declared __enter__",
        "Self on a declared object",
        "an undeclared __enter__",
        "an outside context manager",
        "an async with, which runs __aenter__",
    ],
)
def test_a_with_s_target_is_of_the_class_its_context_manager_s_enter_declares(code: str, called: bool) -> None:
    """codegraph 0.5.0, item 1: `with obj as x` gives `x` the class `obj`'s class declares `__enter__` returns, `obj`
    a constructor's object or a declared one; an `__enter__` with no annotation, or one outside, gives none."""
    g = shop(f"from shop.billing import Billing\n{code}")
    assert bool(calling(g)) is called


PASSED = (
    "import copy\nimport dataclasses\nimport typing\nfrom contextlib import closing\nfrom copy import deepcopy\n"
    "from typing import cast\nfrom helpers import replace\n"
    "@dataclasses.dataclass\nclass Cfg:\n    name: str = ''\n    def run(self):\n        pass\n"
    "    def close(self):\n        pass\n"
    "class Own:\n    def __copy__(self):\n        return Cfg()\n    def run(self):\n        pass\n"
    "class Tree:\n    def view(self):\n        v = copy.copy(self)\n        v.run()\n    def run(self):\n        pass\n"
    "def chained(x):\n"
    "    typing.cast(Cfg, x).run()\n"
    "    copy.copy(Cfg()).run()\n"
    "    deepcopy(Cfg()).run()\n"
    "    dataclasses.replace(Cfg(), name='b').run()\n"
    "    copy.copy(x).run()\n"
    "    copy.copy(Own()).run()\n"
    "    closing(Cfg()).run()\n"
    "    replace(Cfg()).run()\n"
    "def bound(x):\n"
    "    c = cast('Cfg', x)\n    c.run()\n"
    "    d = copy.copy(Cfg())\n    d.run()\n"
    "    with closing(Cfg()) as e:\n        e.run()\n"
    "class Holder:\n    def __init__(self, x):\n        self.cfg = cast(Cfg, x)\n    def go(self):\n"
    "        self.cfg.run()\n"
)


def test_a_standard_library_function_that_returns_its_argument_gives_the_argument_s_class() -> None:
    """The owner's approval of 2026-12-17, against CPython 3.14: `typing.cast(T, x)` returns `x`, declared a `T`;
    `copy.copy(x)`, `copy.deepcopy(x)` and `dataclasses.replace(x, ...)` an object of `x`'s class, where no class here
    on its way defines `__copy__` (`__deepcopy__`), `__reduce_ex__` or `__reduce__` (`Own()`'s copy is a `Cfg`);
    `with contextlib.closing(x) as e` binds `x`, while `closing(x)` itself is a `closing` object (its `run` raises
    AttributeError). Each read as an outside class's object made the call `external` (36 `typing.cast` calls of
    site-packages); where the argument's class is not known, the result is of no class known, never outside. Read by
    the callee's dotted name as the file imports it: `helpers.replace` here is no `dataclasses.replace`."""
    g = graph(
        {
            "m.py": PASSED,
            "helpers.py": (
                "class Other:\n    def run(self):\n        pass\ndef replace(x) -> Other:\n    return Other()\n"
            ),
        }
    )
    found = sorted((one.user, one.line, one.status, one.symbol) for one in g.uses if one.name.endswith(".run"))
    assert found == [
        ("Holder.go", 46, "local", "m.py::Cfg.run"),
        ("Tree.view", 23, "local", "m.py::Tree.run"),
        ("bound", 37, "local", "m.py::Cfg.run"),
        ("bound", 39, "local", "m.py::Cfg.run"),
        ("bound", 41, "local", "m.py::Cfg.run"),
        ("chained", 27, "local", "m.py::Cfg.run"),
        ("chained", 28, "local", "m.py::Cfg.run"),
        ("chained", 29, "local", "m.py::Cfg.run"),
        ("chained", 30, "local", "m.py::Cfg.run"),
        ("chained", 31, "unresolved", ""),
        ("chained", 32, "unresolved", ""),
        ("chained", 33, "external", ""),
        ("chained", 34, "local", "helpers.py::Other.run"),
    ]


def test_a_call_that_may_return_its_argument_read_no_further_is_of_no_class_never_outside() -> None:
    """Never guess: where the argument's class is not read, what `typing.cast`, `copy.copy`, `copy.deepcopy` or
    `dataclasses.replace` returns is of no class known, never an object of a class outside (the owner's approval of
    2026-12-17): `deepcopy(x, memo)` returns `memo`'s object where it holds one, a subclass here that may be `self`'s
    defines `__copy__`, a name bound to two such calls that give two classes (one of which is none), a function bound
    by an alias (`cp`), each checked under CPython 3.14; two that give one class give it (`agreed`)."""
    g = graph(
        {
            "m.py": (
                "import copy\nfrom copy import copy as cp\n"
                "class Cfg:\n    def run(self):\n        pass\n"
                "    def again(self, memo):\n        copy.deepcopy(self, memo).run()\n"
                "    def view(self):\n        copy.copy(self).run()\n"
                "class Sub(Cfg):\n    def __copy__(self):\n        return 1\n"
                "def two(flag):\n    c = copy.copy(Cfg())\n    if flag:\n        c = copy.copy(Sub())\n    c.run()\n"
                "def alias():\n    cp(Cfg()).run()\n"
                "def agreed(flag):\n    a = copy.copy(Cfg())\n    if flag:\n        a = copy.copy(Cfg())\n    a.run()\n"
            )
        }
    )
    assert [one.status for one in g.uses if one.user == "agreed" and one.name == "a.run"] == ["local"]
    found = sorted((one.user, one.status) for one in g.uses if one.name.endswith(".run") and one.user != "agreed")
    assert found == [
        ("Cfg.again", "unresolved"),
        ("Cfg.view", "unresolved"),
        ("alias", "unresolved"),
        ("two", "unresolved"),
    ]


def test_a_with_over_a_name_bound_to_closing_binds_the_argument() -> None:
    """Review round 1 of 0.5.2, checked under CPython 3.14: `y = closing(Cfg()); with y as z` binds `z` to the `Cfg`,
    as `with closing(Cfg()) as z` does (`closing.__enter__` returns its thing), where `z.run()` read the `closing`
    object's member, outside. A function here named `closing` (whose object's `__enter__` is read, as any object's)
    and an `async with` (a `closing` has no `__aenter__`: TypeError) stay as they were."""
    g = graph(
        {
            "m.py": (
                "import contextlib\nfrom contextlib import closing\n"
                "class Cfg:\n    def run(self):\n        pass\n    def close(self):\n        pass\n"
                "def f():\n    y = closing(Cfg())\n    with y as z:\n        z.run()\n"
                "    q = contextlib.closing(Cfg())\n    with q as r:\n        r.run()\n"
                "def g():\n    def closing(x):\n        return x\n"
                "    y = closing(Cfg())\n    with y as z:\n        z.run()\n"
                "async def h():\n    y = closing(Cfg())\n    async with y as z:\n        z.run()\n"
            )
        }
    )
    found = [(one.user, one.name, one.status, one.symbol) for one in g.uses if one.name.endswith(".run")]
    assert found == [
        ("f", "z.run", "local", "m.py::Cfg.run"),
        ("f", "r.run", "local", "m.py::Cfg.run"),
        ("g", "z.run", "unresolved", ""),
        ("h", "z.run", "external", ""),
    ]


#: Each call that may return its argument, as a chain binds `x` to it again and again, and how a member of what it
#: gives is used: through `with x as y` for `closing`, whose own object has no `run`.
CHAINS = {
    "dataclasses.replace(x, a=1)": "    x.run()\n",
    "copy.copy(x)": "    x.run()\n",
    "contextlib.closing(x)": "    with x as y:\n        y.run()\n",
}


@pytest.mark.parametrize(("call", "lines"), [("dataclasses.replace(x, a=1)", 170), *((one, 2_000) for one in CHAINS)])
def test_a_long_chain_of_calls_that_may_return_their_argument_reads_one_call_without_recursion(
    call: str, lines: int
) -> None:
    """The read-only audit of 2026-12-23: `cfg = replace(cfg, a=i)` about 170 times in one function raised
    RecursionError from `extract`, so `build` lost the whole graph, and chains of `copy.copy` and `contextlib.closing`
    near 200 alike: each argument's class was read through every call before it, to be dropped. One call is read,
    never one inside another, as before: after the first, `x` is a `Cfg`; after any more, of no class known."""
    use = CHAINS[call]
    body = "".join(f"    x = {call}\n" + (use if at == 0 else "") for at in range(lines))
    text = (
        "import contextlib\nimport copy\nimport dataclasses\n@dataclasses.dataclass\nclass Cfg:\n    a: int = 0\n"
        f"    def run(self):\n        pass\n    def close(self):\n        pass\ndef f():\n    x = Cfg()\n{body}{use}"
    )
    g = graph({"m.py": text, "a.py": "def ok():\n    pass\n"})
    assert all(one.parsed for one in g.files)
    assert [(one.status, one.symbol) for one in g.uses if one.name.endswith(".run")] == [
        ("local", "m.py::Cfg.run"),
        ("unresolved", ""),
    ]


NOTIFY = (
    "from lib import Outside, Remote\n"
    "class Base:\n    def send(self):\n        pass\n"
    "class Email:\n    def send(self):\n        pass\n    kind = 'email'\n"
    "class Sms:\n    def send(self):\n        pass\n    kind = 'sms'\n"
    "class Pager(Base):\n    pass\n"
    "class Fax(Base):\n    pass\n"
    "class Mute:\n    pass\n"
    "class Relay(Remote):\n    pass\n"
    "class Out:\n    billing: Email\n"
    "class Back:\n    billing: Email\n"
    "def make():\n    return Email()\n"
)


def notified(first: str, second: str, use: str = "n.send()") -> Graph:
    """n.py's classes, and `notify` binding `n` to `first` on one branch and `second` on the other before `use`."""
    return graph(
        {
            "n.py": f"{NOTIFY}def notify(flag, items):\n    if flag:\n        n = {first}\n    else:\n"
            f"        n = {second}\n    {use}\n"
        }
    )


@pytest.mark.parametrize(
    ("first", "second", "status", "reached"),
    [
        ("Email()", "Sms()", "ambiguous", ("n.py::Email.send", "n.py::Sms.send")),
        ("Pager()", "Fax()", "local", "n.py::Base.send"),
        ("Email()", "Mute()", "local", "n.py::Email.send"),
        ("Email()", "None", "local", "n.py::Email.send"),
        ("Email()", "make()", "local", "n.py::Email.send"),
        ("Email()", "items", "unresolved", ""),
        ("Mute()", "Mute()", "unresolved", ""),
        ("Outside()", "Remote()", "external", ""),
        ("Email()", "Relay()", "local", "n.py::Email.send"),
        ("Out()", "Back()", "unresolved", ""),
    ],
    ids=[
        "two classes, each with its own method",
        "two classes whose method is one inherited definition",
        "a class that lacks the method, whose object raises",
        "None beside one class",
        "a function's undeclared result of the same class beside it",
        "a parameter beside a class",
        "no class with the method",
        "two classes outside",
        "a class here beside one whose base outside may hold the method, a limit",
        "past an attribute of each class, a limit",
    ],
)
def test_a_member_of_an_object_two_declared_classes_may_make_is_ambiguous_between_their_members(
    first: str, second: str, status: str, reached: str | tuple[str, ...]
) -> None:
    """adk-review's ask (amb #1234, its yes on the shape in #1240; codegraph 0.5.0, item 1): where every binding that
    may reach a use gives a declared class, but not one class, the member is each class's member as `lookup` gives
    it, `ambiguous` between two or more definitions, a "may" as an import two files answer is; one definition, `local`.
    A class that lacks the member adds none, its object raising there (CPython 3.14: AttributeError); any binding of no
    declared class leaves the use untyped, as agreed (amb #1226). Named limits: a candidate set holds this project's
    classes alone, so a class whose base outside may define the member adds nothing beside one here that does; and a
    member past an attribute of each class (`n.billing.send()`) is not joined part by part, the use untyped (none in
    the corpus of 0.5.0)."""
    use = "n.billing.send()" if "Out" in first else "n.send()"
    (call,) = [one for one in notified(first, second, use).uses if one.name == use[:-2] and one.kind == "call"]
    assert (call.status, call.candidates or call.symbol) == (status, reached)


def test_callers_list_a_call_whose_candidates_hold_the_definition() -> None:
    """A call ambiguous between two methods may run either: each method's `callers` lists it, as a dispatch's override
    is listed, and `uses_of` and `used_by` too; the read of a class variable is ambiguous so as well."""
    g = notified("Email()", "Sms()", "n.send()\n    n.kind")
    for method in ("n.py::Email.send", "n.py::Sms.send"):
        assert [(one.user, one.line) for one in g.callers(method)] == [("notify", 32)]
        assert g.used_by(method) == ("n.py::notify",)
    (read,) = [one for one in g.uses if one.name == "n.kind"]
    assert (read.kind, read.status, read.candidates) == ("read", "ambiguous", ("n.py::Email.kind", "n.py::Sms.kind"))
    assert Graph.from_json(g.to_json()) == g


def test_a_use_ambiguous_between_declared_classes_dispatches_to_each_candidate_s_overrides() -> None:
    """Where a subclass's object may be one of the classes (a parameter's declared type, not a constructor's), the use
    dispatches as a declared type's use does: each override of each candidate may run (CPython 3.14: `notify(Loud())`
    runs `Loud.send`), and its `callers` list the call."""
    g = graph(
        {
            "n.py": "class Email:\n    def send(self):\n        pass\nclass Loud(Email):\n    def send(self):\n"
            "        pass\nclass Sms:\n    def send(self):\n        pass\ndef notify(n: Email, flag):\n    if flag:\n"
            "        n = Sms()\n    n.send()\n"
        }
    )
    (call,) = [one for one in g.uses if one.name == "n.send"]
    assert (call.status, call.candidates, call.dispatch) == ("ambiguous", ("n.py::Email.send", "n.py::Sms.send"), True)
    assert [one.line for one in g.callers("n.py::Loud.send")] == [13]
    assert g.used_by("n.py::Loud.send") == ("n.py::notify",)
    assert Graph.from_json(g.to_json()) == g


def test_a_candidate_a_change_removes_is_an_ambiguous_use_never_a_broken_one() -> None:
    """`diff`: a use ambiguous between two methods, one of them renamed, lists that candidate apart, in `ambiguous`,
    never broken, as Python may run the other (CPython 3.14: the Email branch runs `send`)."""
    base = notified("Email()", "Sms()")
    head = graph({"n.py": base_text().replace("class Sms:\n    def send", "class Sms:\n    def post")})
    delta = diff(base, head)
    assert delta.broken_uses == ()
    assert [(one.head.name, one.lost) for one in delta.ambiguous] == [("n.send", "n.py::Sms.send")]


@pytest.mark.parametrize("where", ["parameter", "variable"])
@pytest.mark.parametrize(
    ("declared", "status", "reached"),
    [
        ("Email | Sms", "ambiguous", ("n.py::Email.send", "n.py::Sms.send")),
        ("Union[Email, Sms]", "ambiguous", ("n.py::Email.send", "n.py::Sms.send")),
        ("Email | Sms | None", "ambiguous", ("n.py::Email.send", "n.py::Sms.send")),
        ("Optional[Union[Email, Sms]]", "ambiguous", ("n.py::Email.send", "n.py::Sms.send")),
        ("'Email | Sms'", "ambiguous", ("n.py::Email.send", "n.py::Sms.send")),
        ("Union['Email', 'Sms', 'None']", "ambiguous", ("n.py::Email.send", "n.py::Sms.send")),
        ("Pager | Fax", "local", "n.py::Base.send"),
        ("Email | Mute", "local", "n.py::Email.send"),
        ("Email | Email", "local", "n.py::Email.send"),
        ("Mute | Pager | Mute", "local", "n.py::Base.send"),
        ("Outside | Remote", "external", ""),
        ("Email | Relay", "local", "n.py::Email.send"),
        ("Email | int", "unresolved", ""),
        ("Email | list[Sms]", "unresolved", ""),
        ("type[Email] | type[Sms]", "unresolved", ""),
        ("Email | Nowhere", "unresolved", ""),
        ("Email | Sms | 'None'", "unresolved", ""),
        ("Optional[Email, Sms]", "unresolved", ""),
        ("Any | Email", "unresolved", ""),
        ("typing.Any | Email", "unresolved", ""),
    ],
    ids=[
        "two classes, each with its own method",
        "typing's Union",
        "and None",
        "Optional of a Union",
        "quoted whole",
        "quoted members",
        "two classes whose method is one inherited definition",
        "a class that lacks the method",
        "one class twice",
        "one class twice beside one that lacks the method",
        "two classes outside",
        "a class here beside one whose base outside may hold the method, a limit",
        "a type of Python's own beside a class",
        "a member that names no class",
        "the classes themselves, a limit",
        "a name bound nowhere",
        "a quoted None beside a bar, no None",
        "Optional of two, which takes one",
        "typing's Any beside a class, which may be any class",
        "typing's Any by its module",
    ],
)
def test_a_member_of_an_object_a_declared_union_names_is_read_as_each_class_bound_apart(
    where: str, declared: str, status: str, reached: str | tuple[str, ...]
) -> None:
    """adk-review's ask (amb #1294): `bill: Billing | Card` gives the object a class of the union, so `bill.charge()`
    runs `Billing.charge` or `Card.charge` as the object is (CPython 3.14), where 0.5.0 read the parameter as of no
    class, even `Billing | Billing`. A declared union, a parameter's or a variable's, is read as its members bound on
    branches apart are (the test above, row for row): candidates, a class that lacks the member adding none, None left
    out, Python's own type or an unbound name leaving the use untyped, classes outside `external`. Named limit:
    `type[A] | type[B]`, whose value is a class itself, is not read."""
    code = (
        f"def notify(n: {declared}):\n    n.send()\n"
        if where == "parameter"
        else f"def notify(source):\n    n: {declared} = source()\n    n.send()\n"
    )
    g = graph({"n.py": f"{NOTIFY}import typing\nfrom typing import Any, Optional, Union\n{code}"})
    (call,) = [one for one in g.uses if one.name == "n.send" and one.kind == "call"]
    assert (call.status, call.candidates or call.symbol) == (status, reached)
    assert call.on == ("object" if call.status in ("local", "ambiguous") else "")


def test_callers_list_a_call_on_a_declared_union_under_each_class_and_each_override() -> None:
    """adk-review's probe (amb #1294), as it wrote it: `callers` of `Billing.charge` and of `Card.charge` each list
    `pay`, and, a subclass's object being one a declared type may be, so do an override's (CPython 3.14:
    `pay(Loud())` runs `Loud.charge`); `used_by` too, through JSON alike."""
    g = graph(
        {
            "billing.py": "class Billing:\n    def charge(self, n):\n        return n\n",
            "card.py": "class Card:\n    def charge(self, n):\n        return n\n",
            "loud.py": "from billing import Billing\nclass Loud(Billing):\n"
            "    def charge(self, n):\n        return 0\n",
            "pay.py": "from billing import Billing\nfrom card import Card\n\n\n"
            "def pay(bill: Billing | Card):\n    return bill.charge(1)\n",
        }
    )
    for method in ("billing.py::Billing.charge", "card.py::Card.charge", "loud.py::Loud.charge"):
        assert [(one.path, one.user, one.line) for one in g.callers(method)] == [("pay.py", "pay", 6)]
        assert g.used_by(method) == ("pay.py::pay",)
    assert Graph.from_json(g.to_json()) == g


def test_a_union_naming_self_is_of_no_class_as_its_member_may_be_the_method_s_own_class() -> None:
    """Review round 1 of 0.5.1: `Self` is the method's own class, which `_union` does not read, so `other: Self |
    Leaf` gives no class, as at 0.5.0; read as a class outside, it dropped beside `Leaf` and `other.go()` was `local`
    `Leaf.go`, certain, where CPython runs `Node.go` for a `Node` passed."""
    code = (
        "from typing import Self\nclass Leaf:\n    def go(self):\n        pass\n"
        "class Node:\n    def go(self):\n        pass\n    def merge(self, other: Self | Leaf):\n        other.go()\n"
    )
    g = graph({"n.py": code})
    assert [(one.status, one.symbol, one.candidates) for one in g.uses if one.name == "other.go"] == [
        ("unresolved", "", ())
    ]


@pytest.mark.parametrize(
    ("declared", "status", "symbol"),
    [("Config | dict", "local", "svc.py::Config.get"), ("'Config | str'", "local", "svc.py::Config.get")],
)
def test_a_test_s_parameter_declared_as_a_union_not_read_takes_the_fixture_s_value(
    declared: str, status: str, symbol: str
) -> None:
    """Review round 1 of 0.5.1: a test's or a fixture's parameter declared as a union `_union` reads but no class
    settles (a builtin beside a class) is read as an undeclared one is, by the fixture's value (`_requests`), as at
    0.5.0; pytest passes the fixture's object whatever the parameter declares."""
    g = graph(
        {
            "svc.py": "class Config:\n    def get(self):\n        pass\n",
            "tests/conftest.py": "import pytest\nfrom svc import Config\n@pytest.fixture\ndef cfg() -> Config:\n"
            "    return Config()\n",
            "tests/test_c.py": f"from svc import Config\ndef test_x(cfg: {declared}):\n    cfg.get()\n",
        }
    )
    assert [(one.status, one.symbol) for one in g.uses if one.name == "cfg.get"] == [(status, symbol)]


def test_pytest_s_own_fixture_declared_as_a_union_not_read_is_outside_as_undeclared() -> None:
    """Review round 1 of 0.5.1: `tmp_path: "Path | str"` is pytest's own fixture's object, outside, as `tmp_path`
    undeclared is (0.5.0); never an unresolved call, which `possible_callers` would list as a lead."""
    g = graph(
        {
            "tests/test_p.py": "from pathlib import Path\ndef test_z(tmp_path: 'Path | str'):\n"
            "    tmp_path.joinpath('a')\n"
        }
    )
    assert [one.status for one in g.uses if one.name == "tmp_path.joinpath"] == ["external"]


@pytest.mark.parametrize(
    "bound",
    [
        "def test_x(monkeypatch, n: Email | Sms):\n",
        "def test_x(monkeypatch, flag):\n    if flag:\n        n = Email()\n    else:\n        n = Sms()\n",
    ],
    ids=["a declared union", "two branches"],
)
def test_a_patch_of_a_member_no_candidate_class_defines_is_kept_unresolved(bound: str) -> None:
    """Review round 1 of 0.5.1: patching a member none of an object's classes defines raises AttributeError, whichever
    the object is (pytest 9.2's `monkeypatch.setattr`), so the target is kept, `unresolved`, as for an object of one
    class: a comparison of two graphs looks for it (amb #1180). It left no record, as an object's member read is
    none where no class holds it; a member one class defines stays that class's."""
    code = f"{NOTIFY}{bound}    monkeypatch.setattr(n, 'missing', 1)\n    monkeypatch.setattr(n, 'kind', 'x')\n"
    g = graph({"tests/test_n.py": code})
    reads = sorted((one.name, one.status, one.symbol, one.candidates) for one in g.uses if one.name.startswith("n."))
    assert reads == [
        ("n.kind", "ambiguous", "", ("tests/test_n.py::Email.kind", "tests/test_n.py::Sms.kind")),
        ("n.missing", "unresolved", "", ()),
    ]


@pytest.mark.parametrize(
    "patch",
    ["monkeypatch.setattr(n, 'missing', 1, raising=False)", "mock.patch.object(n, 'missing', create=True)"],
    ids=["raising=False", "create=True"],
)
def test_a_lenient_patch_of_a_member_no_candidate_class_defines_builds_and_is_no_use(patch: str) -> None:
    """Review round 2 of 0.5.1: a patch told to let a missing member be (`_let_be`) re-reads its owner, the object
    itself, which no candidate class's reading took with no member: `build` raised IndexError. The object exists, so
    the patch runs and is no use, as on one class's object (pytest 9.2, CPython 3.14)."""
    code = f"from unittest import mock\n{NOTIFY}def test_x(monkeypatch, n: Email | Sms):\n    {patch}\n"
    g = graph({"tests/test_n.py": code})
    assert [one for one in g.uses if one.name == "n.missing"] == []


def test_a_test_s_parameter_whose_union_names_no_class_here_is_of_no_class_a_limit() -> None:
    """Review round 2 of 0.5.1, a named limit: a union member that names something here that is no class (a
    `TypeVar`, a variable) leaves the object of no class in `link`, after `uses` read the union, so the fixture's value
    is not read beside it, as it is for a union `uses` reads no class in (`Config | dict`). Rare; kept unresolved."""
    g = graph(
        {
            "svc.py": "from typing import TypeVar\nT = TypeVar('T')\nclass Config:\n    def get(self):\n        pass\n",
            "tests/conftest.py": "import pytest\nfrom svc import Config\n@pytest.fixture\ndef cfg() -> Config:\n"
            "    return Config()\n",
            "tests/test_c.py": "from svc import Config, T\ndef test_x(cfg: Config | T):\n    cfg.get()\n",
        }
    )
    assert [one.status for one in g.uses if one.name == "cfg.get"] == ["unresolved"]


def test_a_union_of_as_many_nodes_as_the_bound_is_read() -> None:
    """Review round 2 of 0.5.1: `_union` reads a union of `PARTS` nodes, as its docstring says; one more is refused."""
    from codegraph.uses import PARTS

    members = " | ".join(f"C{i}" for i in range(PARTS // 2))
    classes = "".join(f"class C{i}:\n    def m(self):\n        pass\n" for i in range(PARTS // 2 + 1))
    for declared, read in ((f"Optional[{members}]", True), (f"Optional[{members} | C{PARTS // 2}]", False)):
        g = graph({"m.py": f"from typing import Optional\n{classes}def f(x: {declared}):\n    x.m()\n"})
        (call,) = [one for one in g.uses if one.name == "x.m"]
        assert (call.status == "ambiguous") is read, declared


DYNAMIC = (
    "class A:\n    def go(self):\n        pass\n"
    "class B:\n    def __getattr__(self, name):\n        return print\n"
    "class C:\n    def __getattribute__(self, name):\n        return print\n"
)


@pytest.mark.parametrize(
    "bound",
    [
        "def f(x: A | B):\n",
        "def f(x: A | C):\n",
        "def f(flag):\n    if flag:\n        x = A()\n    else:\n        x = B()\n",
    ],
    ids=["a union with __getattr__", "a union with __getattribute__", "two branches"],
)
def test_a_member_one_class_lacks_but_may_answer_at_run_time_leaves_the_object_of_no_class(bound: str) -> None:
    """Review round 3 of 0.5.1: a class whose `__getattr__` or `__getattribute__` is defined here answers a member it
    lacks at run time (CPython 3.14: `B().go()` calls what `__getattr__` returns), so `x.go()` may run `A.go` or that:
    of no class known, unresolved, as `x: B` alone is, never `A.go` read as certain (the never-guess rule)."""
    g = graph({"m.py": f"{DYNAMIC}{bound}    x.go()\n"})
    assert [(one.status, one.symbol, one.candidates) for one in g.uses if one.name == "x.go"] == [
        ("unresolved", "", ())
    ]


def test_a_patch_of_a_member_a_fixture_s_class_lacks_is_kept_unresolved() -> None:
    """Review round 3 of 0.5.1 (there before): the value pytest passes from a fixture is read `strict` for a patch, as
    any object is, so a patch of a member its class lacks is kept, `unresolved`, where it left no record."""
    g = graph(
        {
            "svc.py": "class Config:\n    def get(self):\n        pass\n",
            "tests/conftest.py": "import pytest\nfrom svc import Config\n@pytest.fixture\ndef cfg() -> Config:\n"
            "    return Config()\n",
            "tests/test_c.py": "def test_x(cfg, monkeypatch):\n    monkeypatch.setattr(cfg, 'missing2', 1)\n"
            "    monkeypatch.setattr(cfg, 'get', 1)\n",
        }
    )
    assert sorted((one.name, one.status, one.symbol) for one in g.uses if one.name.startswith("cfg.")) == [
        ("cfg.get", "local", "svc.py::Config.get"),
        ("cfg.missing2", "unresolved", ""),
    ]


@pytest.mark.parametrize(
    "second", ["class Charge:\n    pass\n", "class Charge:\n    def charge(self):\n        pass\n"]
)
def test_a_patch_past_an_attribute_of_several_classes_follows_one_rule(second: str) -> None:
    """Review round 3 of 0.5.1: a patch through an attribute of an object of several classes is not joined part by
    part, as any use through one is, whether or not a class's attribute holds the member: one rule, no record."""
    code = (
        f"from unittest import mock\nclass Billing:\n    pass\n{second}"
        "class A:\n    billing: Billing\nclass B:\n    billing: Charge\n"
        "def test_x(n: A | B):\n    mock.patch.object(n.billing, 'charge')\n"
    )
    g = graph({"tests/test_n.py": code})
    assert [one for one in g.uses if one.name == "n.billing.charge"] == []


def test_a_variable_declared_a_union_and_made_one_class_is_that_class() -> None:
    """Review round 3 of 0.5.1: `x: A | B = A()` holds an `A`, as a type checker narrows on assignment (CPython 3.14
    runs `A.go`), so `callers(B.go)` does not list it; a value of no class of the union keeps the union. Narrowed, it
    reads as `x: A = A()` does, a declared type that dispatches (review round 4 of 0.5.1: one value, one reading)."""
    code = (
        "class A:\n    def go(self):\n        pass\nclass B:\n    def go(self):\n        pass\n"
        "def f(make):\n    x: A | B = A()\n    x.go()\n    y: A | B = make()\n    y.go()\n"
    )
    g = graph({"m.py": code})
    assert [
        (one.name, one.status, one.symbol or one.candidates, one.dispatch) for one in g.uses if one.name.endswith(".go")
    ] == [
        ("x.go", "local", "m.py::A.go", True),
        ("y.go", "ambiguous", ("m.py::A.go", "m.py::B.go"), True),
    ]


FIXTURED = {
    "svc.py": "class Config:\n    def get(self):\n        pass\nclass Lazy:\n    def __getattr__(self, name):\n"
    "        return 1\n",
    "tests/conftest.py": "import pytest\nfrom svc import Config, Lazy\n@pytest.fixture\ndef cfg() -> Config:\n"
    "    return Config()\n@pytest.fixture\ndef lazy() -> Lazy:\n    return Lazy()\n",
}


@pytest.mark.parametrize(
    "patch",
    [
        "monkeypatch.setattr(cfg, 'missing', 1, raising=False)",
        "mock.patch.object(cfg, 'missing', 1, create=True)",
        "monkeypatch.setattr(lazy, 'missing', 1)",
        "mock.patch.object(x, 'missing', 1)",
    ],
    ids=[
        "lenient on a fixture's value",
        "create on a fixture's value",
        "__getattr__ on a fixture's value",
        "__getattr__ on a declared object",
    ],
)
def test_a_patch_that_runs_on_a_fixture_s_or_a_declared_object_is_no_use(patch: str) -> None:
    """Review round 4 of 0.5.1: a patch told to let a missing member be runs, and so does one of a member a class
    answers through `__getattr__` (pytest 9.2's `getattr(target, name)` succeeds): no use, never a target kept as
    missing, on a fixture's value as on any object."""
    code = (
        f"from unittest import mock\nfrom svc import Lazy\ndef test_x(cfg, lazy, monkeypatch, x: Lazy):\n    {patch}\n"
    )
    g = graph({**FIXTURED, "tests/test_p.py": code})
    assert [one.status for one in g.uses if one.name.endswith(".missing")] == []


def test_a_member_a_subclass_of_a_union_class_defines_is_not_weighed_a_limit() -> None:
    """Review rounds 4 and 5 of 0.5.1, a named limit (there since 0.5.0, two branches too): `x: A | B`'s object may be a
    subclass's, and `B2(B)` defines `go`, which CPython runs for `f(B2())`; `x.go()` still reads `A.go`. Weighing
    subclasses needs a test file's way (`_Ways`), a constructor's exactness and `__new__`'s dispatch each read again
    (round 5: round 4's rule changed library answers by a test file's class); rare, so named, not read."""
    code = (
        "class A:\n    def go(self):\n        pass\nclass B:\n    pass\nclass B2(B):\n    def go(self):\n"
        "        pass\ndef f(x: A | B):\n    x.go()\n"
    )
    g = graph({"m.py": code})
    assert [(one.status, one.symbol) for one in g.uses if one.name == "x.go"] == [("local", "m.py::A.go")]


def test_a_test_file_s_subclass_changes_no_library_answer() -> None:
    """Review round 5 of 0.5.1: a class in a test file no way leads to the library's use changes none of its answers:
    `x.go()` stays `A.go`, and a patch of a member the declared class lacks stays kept, `unresolved`."""
    g = graph(
        {
            "svc.py": "class A:\n    def go(self):\n        pass\nclass Base:\n    pass\n",
            "lib.py": "from unittest import mock\nfrom svc import A, Base\ndef f(x: A | Base):\n    x.go()\n"
            "def g(x: Base):\n    mock.patch.object(x, 'missing', 1)\n",
            "tests/test_z.py": "from svc import Base\nclass Fake(Base):\n    def go(self):\n        pass\n"
            "    def missing(self):\n        pass\n",
        }
    )
    assert sorted((one.name, one.status, one.symbol) for one in g.uses if one.path == "lib.py" and "." in one.name) == [
        ("mock.patch.object", "external", ""),
        ("x.go", "local", "svc.py::A.go"),
        ("x.missing", "unresolved", ""),
    ]


@pytest.mark.parametrize(
    "code",
    [
        "def f(k: type[Lazy]):\n    mock.patch.object(k, 'missing', 1)\n",
        "class Lazier(Lazy):\n    @classmethod\n    def make(cls):\n        mock.patch.object(cls, 'missing', 1)\n",
        "class Base:\n    pass\nclass Sub(Base):\n    def missing(self):\n        pass\n"
        "def f():\n    x: Base | Lazy = Base()\n    mock.patch.object(x, 'missing', 1)\n",
    ],
    ids=["type[Lazy]", "a class method's cls", "an exact constructor's object"],
)
def test_a_patch_that_raises_is_kept_whatever_an_instance_or_a_subclass_could_answer(code: str) -> None:
    """Review round 5 of 0.5.1: `__getattr__` answers an instance's lookup, never the class's (CPython 3.14:
    `mock.patch.object(Lazy, "missing", 1).start()` raises AttributeError), and an exact constructor's object is no
    subclass's: each patch raises, so its target is kept, `unresolved`."""
    lazy = "from unittest import mock\nclass Lazy:\n    def __getattr__(self, name):\n        return 1\n"
    g = graph({"m.py": lazy + code})
    assert [(one.status, one.symbol) for one in g.uses if one.name.endswith(".missing")] == [("unresolved", "")]


def test_a_patch_on_a_union_one_class_may_answer_late_is_of_no_class_as_its_call_is() -> None:
    """Review round 5 of 0.5.1: where one class of the union answers through `__getattr__`, a patch of `go` on the
    object reads no class, as the call `x.go()` does, never `A.go` certain."""
    code = (
        "from unittest import mock\nclass A:\n    def go(self):\n        pass\nclass Lazy:\n"
        "    def __getattr__(self, name):\n        return 1\ndef f(x: A | Lazy):\n    mock.patch.object(x, 'go', 1)\n"
        "    x.go()\n"
    )
    g = graph({"m.py": code})
    assert [(one.kind, one.status, one.symbol) for one in g.uses if one.name == "x.go"] == [("call", "unresolved", "")]


def test_a_declared_union_rebound_by_a_loop_types_no_use_the_loop_s_binding_reaches() -> None:
    """As a declared parameter bound again by a loop types no use the loop's binding reaches (amb #1223), a union's
    does not: `n.send()` past the loop may be any item's."""
    g = graph(
        {"n.py": f"{NOTIFY}def notify(n: Email | Sms, items):\n    for n in items:\n        pass\n    n.send()\n"}
    )
    assert [(one.status, one.candidates) for one in g.uses if one.name == "n.send"] == [("unresolved", ())]


def test_a_member_of_a_declared_union_of_python_s_own_types_is_no_use() -> None:
    """`v: int | str` is of a type of Python's own whichever it is, as `v = 1` and `v = "s"` on two branches are: its
    members are no use (codegraph 0.5.0's rule, the owner's approval of 2026-12-15), as `v: int` alone gives none."""
    g = graph({"m.py": "def f(v: int | str, w: 'bytes | None'):\n    v.upper()\n    v.real\n    w.decode()\n"})
    assert [(one.name, one.status) for one in g.uses if one.name[0] in "vw"] == []


def test_a_call_on_a_declared_union_misfits_only_where_it_fits_no_class_s_method() -> None:
    """`diff`: the call is one of several candidates, as two branches' is (test_misfits.py): a misfit where no class's
    method takes its arguments, none where one does (CPython 3.14: `pay(Card())` runs `Card.charge(1, 2)`)."""

    def paying(card: str, call: str) -> Graph:
        return graph(
            {
                "m.py": "class Billing:\n    def charge(self, n):\n        return n\n"
                f"class Card:\n    def charge(self, {card}):\n        return n\n"
                f"def pay(bill: Billing | Card):\n    return bill.{call}\n"
            }
        )

    assert [one.why for one in diff(paying("n", "charge(1)"), paying("n", "charge(1, 2)")).misfits] == ["too many"]
    assert diff(paying("n, m=0", "charge(1)"), paying("n, m=0", "charge(1, 2)")).misfits == ()


def base_text() -> str:
    return (
        f"{NOTIFY}def notify(flag, items):\n    if flag:\n        n = Email()\n    else:\n        n = Sms()\n"
        "    n.send()\n"
    )


@pytest.mark.parametrize(
    "declared",
    [
        "dict[str, int]",
        "list[int]",
        "set[int]",
        "frozenset[int]",
        "tuple[int, ...]",
        "Optional[dict[str, int]]",
        "dict[str, int] | None",
        "'list[int]'",
    ],
)
def test_a_builtin_container_s_subscript_is_read_as_the_builtin_itself(declared: str) -> None:
    """`d: dict[str, int]` is a `dict` as `d: dict` is: its members are Python's own, no use (an outside audit of item
    1, the lead's probe on 6567b51: the subscript's were kept unresolved), as a parameter or a variable; a loop over it
    still reads its element's class. A module's own `dict` is read as the plain name is, its class's."""
    code = (
        "from typing import Optional\nclass Repo:\n    def save(self):\n        pass\n"
        f"def f(d: {declared}, e: {declared.replace('int', 'Repo')}):\n    d.items()\n    d.copy\n"
        f"    x: {declared} = d\n    x.copy()\n    for r in e:\n        r.save()\n"
    )
    g = graph({"m.py": code})
    assert [(one.name, one.status) for one in g.uses if one.name.split(".")[0] in ("d", "x")] == []
    # a dict's loop gives its keys, `str`'s: Python's own too
    assert [one.symbol for one in g.uses if one.name == "r.save"] == ([] if "dict" in declared else ["m.py::Repo.save"])


def test_a_module_s_own_dict_subscripted_is_read_as_its_plain_name_is() -> None:
    """A class the module names `dict` is read where `dict[...]` declares a value, as `d: dict` reads it."""
    code = (
        "class dict:\n    def items(self):\n        pass\n"
        "def f(d: dict, e: dict[str, int]):\n    d.items()\n    e.items()\n"
    )
    g = graph({"m.py": code})
    assert [(one.name, one.symbol) for one in g.uses if one.name.endswith(".items")] == [
        ("d.items", "m.py::dict.items"),
        ("e.items", "m.py::dict.items"),
    ]


FIXED = "@pytest.fixture\ndef store() -> Store:\n    return Store()\n"
GENERATE = "def pytest_generate_tests(metafunc):\n    metafunc.parametrize('store', [object()])\n"


@pytest.mark.parametrize(
    ("conftest", "test", "called"),
    [
        (FIXED, "def test_save(store):\n    store.save()\n", True),
        (FIXED + GENERATE, "def test_save(store):\n    store.save()\n", False),
        (FIXED, GENERATE + "def test_save(store):\n    store.save()\n", False),
        (
            FIXED,
            "class TestIt:\n    "
            + GENERATE.replace("\n", "\n    ")
            + "def test_save(self, store):\n        store.save()\n",
            False,
        ),
        (FIXED, "from cases import STORES\n@STORES\ndef test_save(store):\n    store.save()\n", False),
        (FIXED, "import cases\n@cases.STORES\ndef test_save(store):\n    store.save()\n", False),
        (FIXED, "import pytest\n@pytest.mark.parametrize(*ARGS)\ndef test_save(store):\n    store.save()\n", False),
        (
            FIXED,
            "import pytest\n@pytest.mark.parametrize(NAMES, [1])\ndef test_save(store):\n    store.save()\n",
            False,
        ),
        (
            FIXED,
            "import pytest\nfrom cases import STORES\npytestmark = STORES\ndef test_save(store):\n    store.save()\n",
            False,
        ),
        (
            FIXED,
            "from cases import STORES\n@STORES\nclass TestIt:\n    def test_save(self, store):\n        store.save()\n",
            False,
        ),
        (FIXED, "import pytest\n@pytest.mark.slow\ndef test_save(store):\n    store.save()\n", True),
        (
            FIXED,
            "import pytest\n@pytest.mark.parametrize('other', [1])\ndef test_save(store, other):\n    store.save()\n",
            True,
        ),
    ],
    ids=[
        "the fixture alone",
        "pytest_generate_tests in conftest.py",
        "pytest_generate_tests in the test module",
        "pytest_generate_tests in the test class",
        "a mark imported by name",
        "a mark imported by its module",
        "parametrize given its names unpacked",
        "parametrize given its names by a name",
        "a module's pytestmark imported",
        "a class's mark imported",
        "a mark of no values",
        "parametrize of another name",
    ],
)
def test_a_parameter_pytest_may_give_a_value_codegraph_does_not_read_is_of_no_class(
    conftest: str, test: str, called: bool
) -> None:
    """Review round 1 of 0.5.0: pytest 9.2 passes a test a value its `pytest_generate_tests` hook parametrizes
    (`metafunc.parametrize("store", [Fake()])`), or a `parametrize` mark imported from another module, or one whose
    names are no literal, gives, in place of the fixture's value, and these are not read: there the parameter is of no
    class, the call unresolved, never `Store.save` (pytest runs `Fake.save`). The request itself is kept, as before. A
    mark through `pytest.mark` that is no `parametrize`, or one that names another parameter, leaves it typed."""
    g = fixtures(conftest, test)
    assert bool(g.callers("app/store.py::Store.save", tests=True)) is called


def test_a_fixture_s_parameter_a_test_it_serves_may_parametrize_is_of_no_class() -> None:
    """A fixture's parameter is what pytest passes a test that uses it (pytest 9.2: `metafunc.parametrize("store",
    ...)` in a conftest.py below the fixture's, or `@pytest.mark.parametrize("store", ...)` on a test that requests a
    fixture requesting `store`, gives that fixture the test's value): where a file the fixture serves (its own, and
    below a conftest.py's folder each file) parametrizes the name, or may (a hook, a mark not read), it is of no
    class. A helper's decorator (`@functools.cache`) is no mark: pytest applies marks to tests alone."""
    base = "@pytest.fixture\ndef service(store) -> str:\n    store.save()\n    return 'saved'\n" + FIXED
    helpers = "import functools\n@functools.cache\ndef helper():\n    return 1\n"
    helpers += "@functools.total_ordering\nclass Kept:\n    pass\n"
    plain = fixtures(base + helpers, "def test_service(service):\n    pass\n")
    assert [one.user for one in plain.callers("app/store.py::Store.save", tests=True)] == ["service"]
    direct = fixtures(
        base, "import pytest\n@pytest.mark.parametrize('store', [object()])\ndef test_service(service):\n    pass\n"
    )
    assert direct.callers("app/store.py::Store.save", tests=True) == ()
    below = graph(
        {
            "app/__init__.py": "",
            "app/store.py": STORE,
            "tests/conftest.py": f"import pytest\nfrom app.store import Store\n{base}",
            "tests/sub/conftest.py": GENERATE,
            "tests/sub/test_store.py": "def test_service(service):\n    pass\n",
        }
    )
    assert below.callers("app/store.py::Store.save", tests=True) == ()


def test_a_fixture_a_stored_fixture_call_marks_types_and_requests_as_any() -> None:
    """Review round 1 of 0.5.0, the simplify pass's drift: `module_fixture = pytest.fixture(scope="module")` then
    `@module_fixture` makes a fixture (pytest 9.2's `--fixtures-per-test` lists it), which `_marks` reads; its own
    parameters request fixtures and its declared return types a test's parameter, as `@pytest.fixture`'s do."""
    conftest = (
        "module_fixture = pytest.fixture(scope='module')\n"
        "@module_fixture\ndef store() -> Store:\n    return Store()\n"
        "@module_fixture\ndef service(store) -> str:\n    store.save()\n    return 'saved'\n"
    )
    g = fixtures(conftest, "def test_save(store, service):\n    store.save()\n")
    assert sorted(one.user for one in g.callers("app/store.py::Store.save", tests=True)) == ["service", "test_save"]


def test_a_fixture_a_plain_module_defines_is_weighed_by_each_file_that_reaches_it() -> None:
    """Review round 2 of 0.5.0: a fixture defined in a plain module serves each test module that imports it (pytest 9.2
    reads the fixtures a test module's namespace holds): `from helpers import client, service` and
    `@pytest.mark.parametrize("client", [Fake()])` on a test requesting `service` runs `Fake.get` in `service`. So a
    fixture is weighed by every file that reaches its own by imports, on up, and below each conftest.py among them."""
    files = {
        "app/__init__.py": "",
        "app/store.py": STORE,
        "tests/helpers.py": "import pytest\nfrom app.store import Store\n"
        + FIXED
        + "@pytest.fixture\ndef service(store):\n    store.save()\n    return 'saved'\n",
        "tests/test_store.py": "from helpers import store, service\ndef test_service(service):\n    pass\n",
    }
    assert [one.user for one in graph(files).callers("app/store.py::Store.save", tests=True)] == ["service"]
    files["tests/test_store.py"] = (
        "import pytest\nfrom helpers import store, service\n"
        "@pytest.mark.parametrize('store', [object()])\ndef test_service(service):\n    pass\n"
    )
    assert graph(files).callers("app/store.py::Store.save", tests=True) == ()
    files["tests/test_store.py"] = "from helpers import store, service\ndef test_service(service):\n    pass\n"
    files["tests/conftest.py"] = "from helpers import *\n"
    files["tests/sub/test_other.py"] = (
        "import pytest\n@pytest.mark.parametrize('store', [object()])\ndef test_other(service):\n    pass\n"
    )
    assert graph(files).callers("app/store.py::Store.save", tests=True) == ()


def test_a_hook_in_a_conftest_py_of_a_folder_whose_name_starts_with_a_dot_is_read() -> None:
    """Review round 2 of 0.5.0: `.ci/conftest.py`'s `pytest_generate_tests` runs for `.ci/test_store.py` (pytest 9.2,
    given the file), so its test's parameter is of no class; the folder's name was read without its dot."""
    g = graph(
        {
            "app/__init__.py": "",
            "app/store.py": STORE,
            ".ci/conftest.py": "import pytest\nfrom app.store import Store\n" + FIXED + GENERATE,
            ".ci/test_store.py": "def test_save(store):\n    store.save()\n",
        }
    )
    assert g.callers("app/store.py::Store.save", tests=True) == ()
