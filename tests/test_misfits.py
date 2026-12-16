"""What `diff` says of the head's calls that cannot run what they reach (`Delta.misfits`) and its imports of a name
their module binds no way (`Delta.missing_imports`): codegraph 0.5.0, agreed with adk-review in amb #1247, #1249, #1251,
#1252 and #1248. Each rule was checked under CPython 3.14: the base's call runs and the head's raises TypeError (or the
import ImportError), or, where none is told, the head's runs."""

from __future__ import annotations

from conftest import graph

from codegraph import Delta, Misfit, diff


def delta_of(files: dict[str, str], head: dict[str, str | None] | None = None) -> Delta:
    """`diff` of `files` and the same files after `head`, a file's text by its path, None for one deleted."""
    after = {**files, **(head or {})}
    return diff(graph(files), graph({path: text for path, text in after.items() if text is not None}))


def misfits_of(delta: Delta) -> list[tuple[str, str, str, str, str]]:
    """Each misfit: the call's user and name as written, the definition it misfits, why, and the name it gives."""
    return [(one.use.user, one.use.name, one.symbol, one.why, one.name) for one in delta.misfits]


def called(definition: str, call: str, after: str = "") -> tuple[dict[str, str], dict[str, str | None]]:
    """A module m.py defining `definition`, and u.py returning `call` from `run`, its statements before it on lines of
    their own (`o = C(); o.m()`), with m.py's head `after`."""
    *before, last = call.split("; ")
    body = "".join(f"    {one}\n" for one in before)
    files = {"m.py": definition, "u.py": f"from m import *\n\ndef run():\n{body}    return {last}\n"}
    return files, ({"m.py": after} if after else {})


def test_each_why_a_function_s_call_no_longer_fits_its_signature() -> None:
    """CPython 3.14's TypeError for each: `f() takes 1 positional argument but 2 were given`, `missing 1 required
    positional argument: 'b'`, `got an unexpected keyword argument 'key'`, `got multiple values for argument 'b'`,
    `got some positional-only arguments passed as keyword arguments: 'a'`, `missing 1 required keyword-only argument:
    'key'`."""
    cases = [
        ("def f(a, b):\n    pass\n", "f(1, 2)", "def f(a):\n    pass\n", ("too many", "")),
        ("def f(a):\n    pass\n", "f(1)", "def f(a, b):\n    pass\n", ("missing", "b")),
        ("def f(a, key=0):\n    pass\n", "f(1, key=2)", "def f(a, size=0):\n    pass\n", ("unknown keyword", "key")),
        ("def f(a, b=0):\n    pass\n", "f(1, b=2)", "def f(b, a=0):\n    pass\n", ("twice", "b")),
        ("def f(a, b=0):\n    pass\n", "f(a=1)", "def f(a, /, b=0):\n    pass\n", ("positional-only", "a")),
        ("def f(a, *, key=0):\n    pass\n", "f(1)", "def f(a, *, key):\n    pass\n", ("missing", "key")),
    ]
    for definition, call, after, why in cases:
        delta = delta_of(*called(definition, call, after))
        assert misfits_of(delta) == [("run", "f", "m.py::f", *why)], (call, after)
        assert all(isinstance(one, Misfit) and one.use.path == "u.py" for one in delta.misfits)


def test_a_keyword_is_read_as_cpython_reads_them_in_the_order_written() -> None:
    """CPython 3.14 reads the keywords in order: the first no parameter takes is a positional-only error where any
    keyword names one (`f(z=1, a=1)` of `def f(a, /)`: 'a'); with `**kw` a positional-only name goes in it, and its
    parameter is then missing (`f(a=1)` of `def f(a, /, **kw)`)."""
    delta = delta_of(*called("def f(a, z=0):\n    pass\n", "f(z=1, a=1)", "def f(a, /):\n    pass\n"))
    assert misfits_of(delta) == [("run", "f", "m.py::f", "positional-only", "a")]
    delta = delta_of(*called("def f(a, **kw):\n    pass\n", "f(a=1)", "def f(a, /, **kw):\n    pass\n"))
    assert misfits_of(delta) == [("run", "f", "m.py::f", "missing", "a")]


def test_a_call_that_passes_star_or_double_star_is_never_a_misfit() -> None:
    """What `*args` or `**kwargs` holds is not read: `f(*args)` of `def f(a)` runs where args holds one."""
    for call in ("f(*args)", "f(1, **kw)", "f(*args, key=1)"):
        files, head = called("def f(a, b):\n    pass\n", call, "def f(a):\n    pass\n")
        files["u.py"] = files["u.py"].replace("def run():", "def run(*args, **kw):")
        assert delta_of(files, head).misfits == (), call


def test_a_misfit_the_base_held_already_is_not_the_change_s() -> None:
    """Paired as uses are, by path, user, name and kind: a call that misfit before the change is not told again, and
    one the change adds beside it, past the base's count, pairs with the base's last."""
    files, head = called("def f():\n    pass\n", "f(1)", "def f():\n    pass\n\n\ndef g():\n    pass\n")
    assert delta_of(files, head).misfits == ()
    head = {"u.py": files["u.py"] + "\n\ndef again():\n    return f(1, 2)\n"}
    assert misfits_of(delta_of(files, head)) == [("again", "f", "m.py::f", "too many", "")]


def test_a_method_on_its_own_object_is_bound_and_through_cls_in_a_class_method_is_not() -> None:
    """CPython 3.14: `self.m(1, 2)` passes the object first (`C.m() takes 2 positional arguments but 3 were given`);
    `cls.m(o, 1)` in a class method passes the class, so `m` takes `o` as its object and runs; `cls.m(o)` misses `x`."""
    base = "class C:\n    def m(self, x, y):\n        pass\n\n    def run(self):\n        return self.m(1, 2)\n"
    delta = delta_of({"m.py": base}, {"m.py": base.replace("x, y", "x")})
    assert misfits_of(delta) == [("C.run", "self.m", "m.py::C.m", "too many", "")]
    made = (
        "class C:\n    def m(self, x):\n        pass\n\n    @classmethod\n    def make(cls, o):\n"
        "        return cls.m(o, 1)\n"
    )
    assert delta_of({"m.py": made}, {"m.py": made.replace("cls.m(o, 1)", "cls.m(o, 1) or 1")}).misfits == ()
    assert misfits_of(delta_of({"m.py": made}, {"m.py": made.replace("cls.m(o, 1)", "cls.m(o)")})) == [
        ("C.make", "cls.m", "m.py::C.m", "missing", "x")
    ]


def test_a_class_method_is_bound_however_called_and_a_static_method_never() -> None:
    """CPython 3.14: `C.k(1)` of `def k(cls)` gives `C.k() takes 1 positional argument but 2 were given`; `C().s(1)`
    of `def s()` gives `C.s() takes 0 positional arguments but 1 was given`."""
    k = "class C:\n    @classmethod\n    def k(cls, x):\n        pass\n"
    assert misfits_of(delta_of(*called(k, "C.k(1)", k.replace("cls, x", "cls")))) == [
        ("run", "C.k", "m.py::C.k", "too many", "")
    ]
    s = "class C:\n    @staticmethod\n    def s(x):\n        pass\n"
    assert misfits_of(delta_of(*called(s, "C().s(1)", s.replace("(x)", "()")))) == [
        ("run", "C().s", "m.py::C.s", "too many", "")
    ]


def test_a_constructor_s_object_is_bound_and_a_class_body_s_own_function_is_not() -> None:
    """CPython 3.14: `C().m(1, 2)` passes the object first; `helper(1, 2)` in the class's own body is the function as
    defined, unbound (`helper() takes 1 positional argument but 2 were given`)."""
    m = "class C:\n    def m(self, x, y):\n        pass\n"
    assert misfits_of(delta_of(*called(m, "C().m(1, 2)", m.replace("x, y", "x")))) == [
        ("run", "C().m", "m.py::C.m", "too many", "")
    ]
    body = "class C:\n    def helper(x, y):\n        return x\n\n    z = helper(1, 2)\n"
    assert misfits_of(delta_of({"m.py": body}, {"m.py": body.replace("x, y", "x")})) == [
        ("C.z", "helper", "m.py::C.helper", "too many", "")
    ]


def test_a_method_is_bound_as_its_call_s_last_name_was_looked_up() -> None:
    """`Use.on` (amb #1271): through its class, `C.m(o, 1)` passes `o` as the object (CPython 3.14: it runs for
    `def m(self, x)` and raises `C.m() takes 1 positional argument but 2 were given` for `def m(self)`); on an object,
    `o.m(1, 2)` passes it first (`C.m() takes 2 positional arguments but 3 were given` for `def m(self, x)`); a
    `type[C]` declaration's value is the class, so `k.m(o, 1)` runs for `def m(self, x)`."""
    m = "class C:\n    def m(self, x):\n        pass\n"
    assert misfits_of(delta_of(*called(m, "C.m(C(), 1)", m.replace("(self, x)", "(self)")))) == [
        ("run", "C.m", "m.py::C.m", "too many", "")
    ]
    two = m.replace("(self, x)", "(self, x, y)")
    assert misfits_of(delta_of(*called(two, "o = C(); o.m(1, 2)", m))) == [("run", "o.m", "m.py::C.m", "too many", "")]
    declared = {"m.py": m + "\n\ndef run(k: type[C], o):\n    return k.m(o, 1)\n"}
    assert delta_of(declared, {"m.py": declared["m.py"].replace("return k", "return 2 and k")}).misfits == ()
    assert [one.on for one in graph(declared).uses if one.name == "k.m"] == ["class"]


def test_a_call_whose_record_does_not_say_how_it_is_bound_misfits_only_where_neither_reading_fits() -> None:
    """`Use.on` empty where nothing settles it: a method whose decorator is not read may be given its class or its
    object (a class property, a hybrid method), so `self.m(1, 2)` in it is read both ways, and is a misfit only where
    neither fits (`self.m()` of `def m(self, x)` misses 'x' either way)."""
    code = (
        "def deco(f):\n    return f\n\n\nclass C:\n    def m(self, x, y):\n        pass\n\n    @deco\n"
        "    def run(self):\n        return self.m(1, 2)\n"
    )
    assert [one.on for one in graph({"m.py": code}).uses if one.name == "self.m"] == [""]
    assert delta_of({"m.py": code}, {"m.py": code.replace("x, y", "x")}).misfits == ()
    missing = code.replace("self.m(1, 2)", "self.m()")
    assert misfits_of(
        delta_of({"m.py": code.replace("self.m(1, 2)", "self.m(1, 2) or self.m")}, {"m.py": missing})
    ) == [("C.run", "self.m", "m.py::C.m", "missing", "x")]


def test_creating_a_class_drops_its_init_s_self_and_a_made_init_is_the_class_s_own() -> None:
    """CPython 3.14: `C(1, 2)` of `def __init__(self, x)` gives `C.__init__() takes 2 positional arguments but 3 were
    given`; a dataclass's made `__init__` the same; a plain subclass of a dataclass runs its base's made one."""
    init = "class C:\n    def __init__(self, x, y):\n        pass\n"
    assert misfits_of(delta_of(*called(init, "C(1, 2)", init.replace("x, y", "x")))) == [
        ("run", "C", "m.py::C.__init__", "too many", "")
    ]
    made = "from dataclasses import dataclass\n\n\n@dataclass\nclass DC:\n    x: int\n    y: int = 0\n"
    plain = "\n\nclass Sub(DC):\n    pass\n"
    head = made.replace("    y: int = 0\n", "")
    assert misfits_of(delta_of(*called(made + plain, "DC(1, 2), Sub(1, 2)", head + plain))) == [
        ("run", "DC", "m.py::DC", "too many", ""),
        ("run", "Sub", "m.py::DC", "too many", ""),
    ]


def test_an_init_that_may_not_be_what_runs_is_not_read() -> None:
    """CPython 3.14: `class E(Exception, Base)` runs Exception's `__init__`, never Base's, so `E(1, 2, 3)` runs; a
    metaclass here may take the call's arguments (`Meta.__call__`), so `C(1, 2)` runs too."""
    init = "class Base:\n    def __init__(self, x):\n        pass\n\n\nclass E(Exception, Base):\n    pass\n"
    assert delta_of(*called(init, "E(1)", init + "\n\ndef g():\n    pass\n")).misfits == ()
    files, head = called(init, "1", init)
    head["u.py"] = files["u.py"].replace("return 1", "return E(1, 2, 3)")
    assert delta_of(files, head).misfits == ()
    meta = (
        "class Meta(type):\n    def __call__(cls, *args):\n        return super().__call__()\n\n\n"
        "class Base:\n    def __init__(self):\n        pass\n\n\nclass C(Base, metaclass=Meta):\n    pass\n"
    )
    files, head = called(meta, "1", meta)
    head["u.py"] = files["u.py"].replace("return 1", "return C(1, 2)")
    assert delta_of(files, head).misfits == ()


def test_a_dispatching_call_misfits_only_where_no_override_fits() -> None:
    """`b.m(1, 2, 3)` on `b: Base` may run each override (CPython 3.14: `Impl.m(self, x, *rest)` takes it); where every
    one misfits it is one, named by the declared method; an unsigned override makes it none. Three arguments, as the
    record of `b: Base`'s `b.m` is that of `b: type[Base]`'s, read both ways (`_Fits._receiver`)."""
    impl = "\n\n\nclass Impl(Base):\n    def m(self, x{}):\n        pass\n"
    base = "class Base:\n    def m(self, x, y, z):\n        pass\n" + impl.format(", y, z")
    run = "\n\ndef run(b: Base):\n    return b.m(1, 2, 3)\n"
    fits = "class Base:\n    def m(self, x):\n        pass\n" + impl.format(", *rest")
    assert delta_of({"m.py": base + run}, {"m.py": fits + run}).misfits == ()
    neither = base.replace(", y, z", "")
    assert misfits_of(delta_of({"m.py": base + run}, {"m.py": neither + run})) == [
        ("run", "b.m", "m.py::Base.m", "too many", "")
    ]
    deco = "\n\ndef deco(f):\n    return f\n"
    unsigned = neither.replace("class Impl(Base):\n", "class Impl(Base):\n    @deco\n") + deco
    assert delta_of({"m.py": base + run}, {"m.py": unsigned + run}).misfits == ()


def test_a_protocol_s_member_reached_on_a_declared_object_is_never_a_misfit() -> None:
    """An object of any class holding the members may stand for a `typing.Protocol` (CPython 3.14: `Impl.m(self, x,
    *rest)`, no subclass of `P`, runs `p.m(1, 2, 3)`), and no override lists it."""
    files = {
        "m.py": "from typing import Protocol\n\n\nclass P(Protocol):\n    def m(self, x, y, z):\n        ...\n\n\n"
        "def run(p: P):\n    return p.m(1, 2, 3)\n"
    }
    assert delta_of(files, {"m.py": files["m.py"].replace(", y, z", "")}).misfits == ()


def test_a_member_of_one_of_several_classes_misfits_only_where_it_fits_none() -> None:
    """`n = Email()` on one branch and `n = Sms()` on the other (codegraph 0.5.0's candidates): `n.send(1, 2, 3)` runs
    where either takes it (CPython 3.14), and is one, named by the first by id, where neither does."""
    send = "    def send(self, x, y, z):\n        pass\n\n\n"
    code = (
        f"class Email:\n{send}class Sms:\n{send}def run(flag):\n    if flag:\n        n = Email()\n    else:\n"
        "        n = Sms()\n    return n.send(1, 2, 3)\n"
    )
    assert delta_of({"m.py": code}, {"m.py": code.replace(", y, z", "", 1)}).misfits == ()
    assert misfits_of(delta_of({"m.py": code}, {"m.py": code.replace(", y, z", "")})) == [
        ("run", "n.send", "m.py::Email.send", "too many", "")
    ]


ABSTRACT = (
    "from abc import ABC, abstractmethod\n\n\nclass Base(ABC):\n    @abstractmethod\n    def run(self):\n"
    "        ...\n\n\nclass Impl(Base):\n    def run(self):\n        return 1\n"
)
STOP = "    @abstractmethod\n    def stop(self):\n        ...\n\n\nclass Impl"


def test_creating_a_class_left_abstract_is_a_misfit_named_by_its_method() -> None:
    """CPython 3.14: `Impl()` once `Base` gains an abstract `stop` raises `Can't instantiate abstract class Impl
    without an implementation for abstract method 'stop'`; `metaclass=ABCMeta` is read as `abc.ABC` is."""
    head = ABSTRACT.replace("\n\nclass Impl", STOP.removesuffix("class Impl") + "class Impl")
    assert misfits_of(delta_of(*called(ABSTRACT, "Impl()", head))) == [
        ("run", "Impl", "m.py::Impl", "abstract", "stop")
    ]
    meta = head.replace("ABC, abstractmethod", "ABCMeta, abstractmethod").replace("(ABC)", "(metaclass=ABCMeta)")
    assert misfits_of(delta_of(*called(ABSTRACT, "Impl()", meta))) == [
        ("run", "Impl", "m.py::Impl", "abstract", "stop")
    ]


def test_an_abstract_method_python_does_not_enforce_is_no_misfit() -> None:
    """CPython 3.14 runs each: `abstractmethod` with no `ABCMeta`; an abstract method of a plain mixin, never in an
    `ABCMeta` class's abstract names; `cls()` in a class method, which may make a subclass that is not abstract; a
    name overridden by a variable; and a base outside the repository (but `abc.ABC`) is not read."""
    plain = "from abc import abstractmethod\n\n\nclass Base:\n    @abstractmethod\n    def run(self):\n        ...\n"
    mixin = plain + "\n\nclass Impl(ABC, Base):\n    pass\n"
    mixin = mixin.replace("import abstractmethod", "import ABC, abstractmethod")
    variable = ABSTRACT.replace("    def run(self):\n        return 1\n", "    run = 1\n")
    outside = ABSTRACT.replace("(ABC)", "(ABC, Sized)").replace(
        "from abc", "from collections.abc import Sized\nfrom abc"
    )
    for code, call in ((plain, "Base()"), (mixin, "Impl()"), (variable, "Impl()"), (outside, "Base()")):
        files, head = called(code, "1", code)
        head["u.py"] = files["u.py"].replace("return 1", f"return {call}")
        assert delta_of(files, head).misfits == (), call
    made = ABSTRACT.replace(
        "        ...\n", "        ...\n\n    @classmethod\n    def make(cls):\n        return cls()\n"
    )
    assert delta_of({"m.py": made}, {"m.py": made.replace("return 1", "return 2")}).misfits == ()


def test_an_import_of_a_name_its_module_binds_no_way_is_missing_once() -> None:
    """CPython 3.14: `from m import f, g`, m binding no `g`, raises ImportError: listed where the change adds it or
    changes the name; one it breaks by removing the name is `broken_imports`', with what it lost, never listed twice;
    and one already missing before is not the change's."""
    files = {"m.py": "def f():\n    pass\n", "u.py": "from m import f\n"}
    added = delta_of(files, {"u.py": "from m import f, g\n"})
    assert [(one.path, one.module, one.name, one.status) for one in added.missing_imports] == [
        ("u.py", "m", "g", "missing")
    ]
    renamed = delta_of(files, {"u.py": "from m import g\n"})
    assert [(one.path, one.name) for one in renamed.missing_imports] == [("u.py", "g")]
    removed = delta_of(files, {"m.py": "def h():\n    pass\n"})
    assert removed.missing_imports == () and [one.lost for one in removed.broken_imports] == ["m.py::f"]
    before = {**files, "u.py": "from m import f, g\n"}
    assert delta_of(before, {"m.py": "def f():\n    return 1\n"}).missing_imports == ()


def test_a_call_site_whose_records_reach_several_definitions_misfits_only_where_it_fits_none() -> None:
    """`super().__init__(extra, loop)` in `Pipe(Mixin, Transport)` is two records, Mixin's `__init__` and Base's: the
    first in the method order takes it (CPython 3.14: `Pipe(1)` runs), so it is none, though Base's alone misfits (the
    standard library's asyncio transports, seven such calls)."""
    code = (
        "class Base:\n    def __init__(self, extra=None):\n        pass\n\n\nclass Mixin(Base):\n"
        "    def __init__(self, extra=None, loop=None):\n        super().__init__(extra)\n\n\n"
        "class Transport(Base):\n    pass\n\n\nclass Pipe(Mixin, Transport):\n"
        "    def __init__(self, loop, extra=None):\n        super().__init__(extra)\n"
    )
    head = code[: code.rindex("super().__init__(extra)")] + "super().__init__(extra, loop)\n"
    assert delta_of({"m.py": code}, {"m.py": head}).misfits == ()


def test_a_member_on_a_metaclass_s_own_receiver_is_never_a_misfit() -> None:
    """`cls.__new__(cls, value)` in `Meta.__call__` runs the class's own `__new__`, never the metaclass's that its
    record reaches (CPython 3.14: `E(1)` runs; the standard library's `EnumType.__call__`)."""
    meta = (
        "class Meta(type):\n    def __new__(metacls, *args):\n        return super().__new__(metacls, *args)\n\n"
        "    def __call__(cls, value):\n        return cls.__new__(cls, value)\n\n\nclass E(metaclass=Meta):\n"
        "    def __new__(cls, value):\n        return object.__new__(cls)\n"
    )
    head = meta.replace("(metacls, *args):", "(metacls, name, bases, ns):").replace("*args)", "name, bases, ns)")
    assert delta_of({"m.py": meta}, {"m.py": head}).misfits == ()


def test_a_call_that_a_class_standing_between_in_a_subclass_s_order_may_take_is_never_a_misfit() -> None:
    """Which runs turns on the object (CPython 3.14): `X(U, Mixin)`, `Mixin(O)`, so `super().m(x, 1)` in `U` runs
    Mixin's for an X and raises for a U; `X(Mixin, O)` runs Mixin's `m` for `self.m(1, 2)` in `O`, which raises for
    an O. Neither is guessed."""
    sup = (
        "class O:\n    def m(self, x):\n        return x\n\n\nclass U(O):\n    def m(self, x):\n"
        "        return super().m(x)\n\n\nclass Mixin(O):\n    def m(self, x, y=0):\n        return x\n\n\n"
        "class X(U, Mixin):\n    pass\n"
    )
    assert delta_of({"m.py": sup}, {"m.py": sup.replace("super().m(x)", "super().m(x, 1)")}).misfits == ()
    mixed = (
        "class O:\n    def m(self, x):\n        return x\n\n    def run(self):\n        return self.m(1)\n\n\n"
        "class Mixin:\n    def m(self, x, y):\n        return x\n\n\nclass X(Mixin, O):\n    pass\n"
    )
    assert delta_of({"m.py": mixed}, {"m.py": mixed.replace("self.m(1)", "self.m(1, 2)")}).misfits == ()


ON = """import abc
from m import C as K
import m


class Meta(type):
    def make(cls):
        return cls.build()

    def build(cls):
        return cls


def deco(f):
    return f


class D(m.C):
    X = m.C()

    def __init__(self):
        self.held = m.C()

    def own(self):
        self.m(1)
        super().m(1)
        self.held.m(1)

    @classmethod
    def made(cls, o):
        cls.m(o, 1)
        super().m(o, 1)
        cls.k(1)

    def __init_subclass__(cls):
        cls.k(1)

    @deco
    def odd(self):
        self.m(1)


def made() -> m.C:
    return m.C()


def kind() -> type[m.C]:
    return m.C


def f(obj: m.C, t: type[m.C], u: "type[m.C] | None", o):
    m.C.m(o, 1)
    K.m(o, 1)
    D.m(o, 1)
    m.C().m(1)
    obj.m(1)
    t.m(o, 1)
    u.m(o, 1)
    made().m(1)
    kind().m(o, 1)
    D.X.m(1)
    local = m.C()
    local.m(1)
    m.helper(1)
    m.C(1)
    o.m(1)
"""


def test_a_call_says_what_its_last_name_was_looked_up_on() -> None:
    """`Use.on` (codegraph 0.5.0, amb #1271), on each call reaching a definition: `class` through a class (`m.C.m`, an
    alias, a subclass), a class method's `cls` and `super()` in it, `__init_subclass__`'s, a `type[C]` declaration and
    a function declared to return one; `object` on a receiver of a plain method and `super()` in it, a constructor's
    object, a declared or made local, a function declared to return an instance, an attribute's value, a class's
    variable's; empty for a module's function, a class called, a method a decorator not read may bind either way, and
    any call reaching nothing here. A metaclass's method's receiver is its object, a class, looked up on the
    metaclass as an object of it (CPython 3.14 binds `cls.build()` in `Meta.make`)."""
    files = {
        "m.py": "class C:\n    def m(self, x):\n        pass\n\n    @classmethod\n    def k(cls, x):\n"
        "        pass\n\n\ndef helper(x):\n    pass\n",
        "u.py": ON,
    }
    found = {(one.user, one.name): one.on for one in graph(files).uses if one.path == "u.py" and one.kind == "call"}
    assert found == {
        ("Meta.make", "cls.build"): "object",
        ("D.own", "self.m"): "object",
        ("D.own", "super().m"): "object",
        ("D.own", "self.held.m"): "object",
        ("D.__init__", "m.C"): "",
        ("D.X", "m.C"): "",
        ("D.made", "cls.m"): "class",
        ("D.made", "super().m"): "class",
        ("D.made", "cls.k"): "class",
        ("D.__init_subclass__", "cls.k"): "class",
        ("D.odd", "self.m"): "",
        ("made", "m.C"): "",
        ("f", "m.C.m"): "class",
        ("f", "K.m"): "class",
        ("f", "D.m"): "class",
        ("f", "m.C"): "",
        ("f", "m.C().m"): "object",
        ("f", "obj.m"): "object",
        ("f", "t.m"): "class",
        ("f", "u.m"): "class",
        ("f", "made"): "",
        ("f", "made().m"): "object",
        ("f", "kind"): "",
        ("f", "kind().m"): "class",
        ("f", "D.X.m"): "object",
        ("f", "local.m"): "object",
        ("f", "m.helper"): "",
        ("f", "o.m"): "",
    }


def test_a_class_defined_again_in_one_list_is_not_read_for_the_code_before_it() -> None:
    """`x = X()` between a function's two `class X` statements runs the first's methods (CPython 3.14: `x.f()` runs
    `def f(self)`), where the graph keeps the second, `def f()`: it is unsigned, as sign.py leaves a definition its
    scope binds again, and `x.f()` is no misfit (the standard library's test_super)."""
    code = (
        "def run():\n    class X:\n        def f(self):\n            return 1\n\n    x = X()\n    x.f()\n\n"
        "    class X:\n        def f():\n            return 2\n\n    return X\n"
    )
    g = graph({"m.py": code})
    assert [one.signed for one in g.symbols if one.qualname == "run.<locals>.X.f"] == [False]
    assert delta_of({"m.py": code.replace("x.f()", "x")}, {"m.py": code}).misfits == ()


def test_a_call_the_change_inserts_is_told_and_an_unchanged_one_meets_its_own_base() -> None:
    """Review round 1 of 0.5.0: paired by path, user, name and kind alone, `f(1, 2, 3, 4)` inserted above the base's
    `f(1, 2, 3)` (a misfit already) and `f(1)` paired with the old misfit and went untold, and the old call, paired
    with `f(1)`, was told. Paired by its arguments too, each unchanged call meets its own base (CPython 3.14: the new
    call raises `f() takes from 1 to 2 positional arguments but 4 were given`)."""
    base = {
        "lib.py": "def f(a, b=0):\n    return a\n",
        "u.py": "from lib import f\n\n\ndef u():\n    f(1, 2, 3)\n    f(1)\n",
    }
    head = {"u.py": "from lib import f\n\n\ndef u():\n    f(1, 2, 3, 4)\n    f(1, 2, 3)\n    f(1)\n"}
    found = delta_of(base, head).misfits
    assert [(one.use.line, one.use.arguments, one.why) for one in found] == [(5, ("", "", "", ""), "too many")]


def test_an_attribute_a_method_sets_over_a_method_of_its_name_runs_in_its_place() -> None:
    """Review round 1 of 0.5.0: `self.handler = cb` in `__init__` beside `def handler(self, a, b)`, the object's own
    attribute comes first (CPython 3.14: `D(lambda a: a * 10).run()` gives 10), so the method may not be what runs:
    unsigned, as a definition bound again is, and `self.handler(1)` is no misfit. Its callers are as they were, `at
    least`: before `__init__` sets it the method runs."""
    code = (
        "class D:\n    def __init__(self, cb):\n        self.handler = cb\n\n    def handler(self, a, b):\n"
        "        return a + b\n\n    def run(self):\n        return self.handler(1)\n"
    )
    g = graph({"m.py": code})
    assert [one.signed for one in g.symbols if one.qualname == "D.handler"] == [False]
    assert [(one.name, one.line) for one in g.callers("m.py::D.handler")] == [("self.handler", 9)]
    assert delta_of({"m.py": code.replace("self.handler(1)", "0")}, {"m.py": code}).misfits == ()


def test_abc_and_its_decorators_are_read_by_the_file_s_own_bindings() -> None:
    """Review round 1 of 0.5.0: `abc.ABC`, `abc.ABCMeta` and the decorators an abstract method keeps were read by the
    import's spelling alone, as sign.py's `origin` does not: a module that binds the name again, `class ABC` under a
    branch or its own `cached_property`, makes another of it (CPython 3.14: `Base()` runs), and is no misfit."""
    shapes = [
        "import sys\nfrom abc import ABC, abstractmethod\n\nif sys.version_info >= (3,):\n    class ABC:\n"
        "        pass\n\n\nclass Base(ABC):\n    @abstractmethod\n    def run(self):\n        ...\n",
        "import sys\nfrom abc import ABC, abstractmethod\nfrom functools import cached_property\n\n"
        "if sys.version_info >= (3,):\n    def cached_property(f):\n        return property(lambda self: 1)\n\n\n"
        "class Base(ABC):\n    @cached_property\n    @abstractmethod\n    def run(self):\n        ...\n",
    ]
    for code in shapes:
        files, head = called(code, "1", code)
        head["u.py"] = files["u.py"].replace("return 1", "return Base()")
        assert delta_of(files, head).misfits == (), code


def test_a_call_or_an_import_past_the_base_s_count_of_its_kind_is_the_change_s() -> None:
    """Review round 3 of 0.5.0: paired one past the base's count with the base's last, a second `f(1, 2, 3)` the change
    adds beside the base's misfit took that one's pair and went untold, as did a second `from lib import g` in another
    function (CPython 3.14: each raises, TypeError, ImportError when `b()` runs). Misfits and missing imports pair one
    to one: one the base holds no more of is the change's."""
    base = {"m.py": "def f(a, b):\n    return a\n\n\ndef g():\n    f(1, 2, 3)\n"}
    head = {"m.py": base["m.py"] + "    f(x, y, z)\n\n\nx = y = z = 0\n"}
    assert [(one.use.line, one.why) for one in delta_of(base, head).misfits] == [(7, "too many")]
    files = {"lib.py": "def f():\n    pass\n", "u.py": "def a():\n    from lib import g\n"}
    added = delta_of(files, {"u.py": files["u.py"] + "\n\ndef b():\n    from lib import g\n"})
    assert [(one.line, one.name) for one in added.missing_imports] == [(6, "g")]
