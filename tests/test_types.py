"""The class a use's object is of, read only from what the code itself declares (codegraph 0.5.0, item 1, amb #1214,
#1215, #1223-#1226): a local's, from the bindings that may reach the use, never from one a later binding replaced."""

from __future__ import annotations

import pytest
from conftest import graph

from codegraph import Graph

BILLING = "class Billing:\n    def charge(self, n):\n        return n\n"
CHARGE = "shop/billing.py::Billing.charge"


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
    ("body", "called"),
    [
        ("for bill in others:\n        pass\n    bill.charge(1)", []),
        ("if others:\n        bill = Other()\n    bill.charge(1)", []),
        ("if others:\n        bill = Other()\n    else:\n        bill = Billing()\n    bill.charge(1)", []),
        ("if others:\n        bill = Billing()\n    bill.charge(1)", [3]),
        ("if others:\n        return\n    else:\n        bill = Other()\n    bill.charge(1)", []),
        ("if others:\n        bill = Other()\n        return\n    bill.charge(1)", [4]),
        ("try:\n        others()\n    except Exception:\n        bill = Other()\n    bill.charge(1)", []),
        ("try:\n        others()\n    except Exception:\n        pass\n    bill.charge(1)", [5]),
        ("try:\n        bill = Other()\n    finally:\n        pass\n    bill.charge(1)", []),
        ("while others:\n        bill.charge(1)\n        bill = Other()", []),
        ("while others:\n        bill.charge(1)\n        if (bill := others):\n            pass", []),
        ("for one in others:\n        bill = Other()\n        break\n    bill.charge(1)", []),
        ("for one in others:\n        bill.charge(1)\n        bill = Billing()", [2]),
        (
            "for one in others:\n        try:\n            break\n        finally:\n            bill = Other()\n"
            "    bill.charge(1)",
            [],
        ),
        ("bill = Other()\n    with others:\n        bill = Billing()\n    bill.charge(1)", []),
        ("[bill.charge(1) for one in others if (bill := one)]", []),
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
    body: str, called: list[int]
) -> None:
    """Every binding that may reach a use must give the same declared class (amb #1226): the parameter's, and the
    branch's, the loop's, the handler's; a branch that returns, or a loop's break, passes its own on; an exception
    may leave a try's body, or a `with`'s whose context manager swallows it, at any line."""
    g = shop(
        f"from shop.billing import Billing\nclass Other:\n    def charge(self, n):\n        pass\n"
        f"def f(bill: Billing, others):\n    {body}\n"
    )
    assert calling(g) == [("shop/use.py", 5 + line) for line in called]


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
