"""How a definition is called (codegraph 0.5.0, item 3, amb #1247-#1252): its parameters as Python writes them, whether
a call is checked against them (`signed`), and what a builtin's, the standard library's or pydantic's decorator or base
makes of it (`marks`). Each signed case's parameters are CPython 3.14's own: the code is run, and its
`inspect.signature` compared (`_cpython`)."""

from __future__ import annotations

import ast
import inspect
import sys
import types

import pytest
from conftest import graph

from codegraph import Graph, Symbol, sign


def _symbol(g: Graph, qualname: str, path: str = "m.py") -> Symbol:
    return next(one for one in g.symbols if (one.path, one.qualname) == (path, qualname))


def _signed(text: str, qualname: str) -> tuple[tuple[str, ...], bool, tuple[str, ...]]:
    held = _symbol(graph({"m.py": text}), qualname)
    return held.params, held.signed, held.marks


def _written(signature: inspect.Signature) -> tuple[str, ...]:
    """A signature as `Symbol.params` writes it."""
    found: list[str] = []
    kinds = [one.kind for one in signature.parameters.values()]
    for at, one in enumerate(signature.parameters.values()):
        named = one.name if one.default is inspect.Parameter.empty else f"{one.name}="
        first = kinds.index(one.kind) == at and inspect.Parameter.VAR_POSITIONAL not in kinds
        if one.kind is inspect.Parameter.KEYWORD_ONLY and first:
            found.append("*")
        if one.kind is inspect.Parameter.VAR_POSITIONAL:
            named = f"*{one.name}"
        elif one.kind is inspect.Parameter.VAR_KEYWORD:
            named = f"**{one.name}"
        found.append(named)
        if one.kind is inspect.Parameter.POSITIONAL_ONLY and inspect.Parameter.POSITIONAL_ONLY not in kinds[at + 1 :]:
            found.append("/")
    return tuple(found)


def _cpython(text: str, qualname: str) -> tuple[str, ...]:
    """The parameters CPython 3.14 gives `qualname` of `text`, run as a module of its own."""
    module = types.ModuleType("signs_probe")
    sys.modules["signs_probe"] = module
    try:
        exec(compile(text, "signs_probe.py", "exec", dont_inherit=True), module.__dict__)
        held = module
        for part in qualname.split("."):
            held = getattr(held, part)
        return _written(inspect.signature(held))
    finally:
        del sys.modules["signs_probe"]


# A function's parameters


@pytest.mark.parametrize(
    "text",
    [
        "def f(a, /, b=1, *args, c, d=2, **kw): pass\n",
        "def f(a, *, b, c=1): pass\n",
        "def f(): pass\n",
        "def f(a, b=1, /): pass\n",
        "async def f(*args, **kwargs): pass\n",
    ],
)
def test_a_function_s_parameters_are_as_python_writes_them(text: str) -> None:
    params, signed, marks = _signed(text, "f")
    assert params == _cpython(text, "f") and signed and marks == ()


def test_a_method_keeps_its_object_s_parameter_and_one_that_keeps_its_signature_is_signed() -> None:
    text = (
        "import abc, functools, typing\n"
        "class C:\n"
        "    def plain(self, a): pass\n"
        "    @staticmethod\n"
        "    def make(a): pass\n"
        "    @classmethod\n"
        "    def build(cls, a=1): pass\n"
        "    @abc.abstractmethod\n"
        "    def must(self): pass\n"
        "    @typing.override\n"
        "    def over(self): pass\n"
        "    @functools.lru_cache(maxsize=4)\n"
        "    def kept(self, a): pass\n"
        "    @functools.cache\n"
        "    def cached(self): pass\n"
    )
    g = graph({"m.py": text})
    held = {one.qualname: (one.params, one.signed, one.marks) for one in g.symbols if one.kind == "method"}
    assert held == {
        "C.plain": (("self", "a"), True, ()),
        "C.make": (("a",), True, ("staticmethod",)),
        "C.build": (("cls", "a="), True, ("classmethod",)),
        "C.must": (("self",), True, ("abstract",)),
        "C.over": (("self",), True, ()),
        "C.kept": (("self", "a"), True, ()),
        "C.cached": (("self",), True, ()),
    }


def test_any_other_decorator_leaves_a_function_unsigned_and_a_property_marked() -> None:
    text = (
        "import contextlib, functools, typing\n"
        "class C:\n"
        "    @property\n"
        "    def size(self): pass\n"
        "    @functools.cached_property\n"
        "    def total(self): pass\n"
        "@contextlib.contextmanager\n"
        "def opened(path): pass\n"
        "@typing.overload\n"
        "def stub(a: int) -> int: ...\n"
    )
    g = graph({"m.py": text})
    held = {one.qualname: (one.signed, one.marks) for one in g.symbols if one.kind != "class"}
    assert held == {
        "C.size": (False, ("property",)),
        "C.total": (False, ("cached_property",)),
        "opened": (False, ()),
        "stub": (False, ("overload",)),
    }


def test_an_overload_s_definition_that_runs_is_signed_its_stubs_none() -> None:
    """`_add` keeps the definition Python runs, the one no `@overload` marks."""
    text = (
        "from typing import overload\n"
        "@overload\n"
        "def f(a: int) -> int: ...\n"
        "@overload\n"
        "def f(a: str) -> str: ...\n"
        "def f(a, b=None): return a\n"
    )
    assert _signed(text, "f") == (("a", "b="), True, ())


def test_a_mark_is_read_by_the_file_s_own_bindings() -> None:
    """A local `property` makes no mark and keeps no signature; an import renamed still names the standard library's;
    one re-exported through a module here is no mark; a name a star import from outside may bind is not read."""
    files = {
        "local.py": "def property(f): return f\nclass C:\n    @property\n    def size(self): pass\n",
        "renamed.py": "from functools import cached_property as cp\nclass C:\n    @cp\n    def size(self): pass\n",
        "compat.py": "from functools import cached_property\n",
        "through.py": "from compat import cached_property\nclass C:\n    @cached_property\n    def size(self): pass\n",
        "starred.py": "from os.path import *\nclass C:\n    @property\n    def size(self): pass\n",
        "plain.py": "class C:\n    @property\n    def size(self): pass\n",
    }
    g = graph(files)
    held = {one.path: one.marks for one in g.symbols if one.qualname == "C.size"}
    assert held == {
        "local.py": (),
        "renamed.py": ("cached_property",),
        "through.py": (),
        "starred.py": (),
        "plain.py": ("property",),
    }


def test_a_name_its_scope_binds_again_is_unsigned() -> None:
    """The definition kept may not be the one that runs: wrapped by an assignment, defined again in another branch,
    or bound again by an import after it."""
    text = (
        "import sys\n"
        "def wrapped(a): pass\n"
        "wrapped = staticmethod(wrapped)\n"
        "if sys.platform == 'win32':\n"
        "    def branch(a): pass\n"
        "else:\n"
        "    def branch(a, b): pass\n"
        "def imported(a): pass\n"
        "from os.path import join as imported\n"
        "def once(a): pass\n"
    )
    g = graph({"m.py": text})
    assert {one.qualname: one.signed for one in g.symbols if one.kind == "function"} == {
        "wrapped": False,
        "branch": False,
        "imported": False,
        "once": True,
    }


WRAPPER = (
    "import functools\n"
    "def logged(fn):\n"
    '    """Logs."""\n'
    "    @functools.wraps(fn)\n"
    "    def wrapper(*args, **kwargs):\n"
    "        return fn(*args, **kwargs)\n"
    "    return wrapper\n"
    "def timed(fn):\n"
    "    @functools.wraps(fn)\n"
    "    def wrapper(*args, **kwargs):\n"
    "        kwargs.pop('timeout', None)\n"
    "        return fn(*args, **kwargs)\n"
    "    return wrapper\n"
)


def test_a_decorator_here_passing_args_and_kwargs_on_whole_keeps_the_signature() -> None:
    """The owner's decision (amb #1245): `@functools.wraps(f)` and `f(*args, **kwargs)` alone, from another file too;
    one that takes a keyword the function does not (`kwargs.pop`) keeps none. CPython 3.14: `go(1)` raises TypeError
    through `logged`, as `go` itself would."""
    files = {
        "deco.py": WRAPPER,
        "m.py": "from deco import logged, timed\n@logged\ndef go(a, b): pass\n@timed\ndef wait(a): pass\n",
    }
    g = graph(files)
    assert (_symbol(g, "go").params, _symbol(g, "go").signed) == (("a", "b"), True)
    assert not _symbol(g, "wait").signed
    assert _cpython(WRAPPER + "@logged\ndef go(a, b): pass\n", "go") == ("a", "b")


# A dataclass


@pytest.mark.parametrize(
    "body",
    [
        "    a: int\n    b: int = 0\n",
        "    a: int\n    i: InitVar[int] = 0\n    c: ClassVar[int] = 5\n    n: int = field(init=False, default=3)\n"
        "    _: KW_ONLY\n    kw: int = 1\n",
        "    a: int\n    b: list = field(default_factory=list)\n    c: int = field(kw_only=True)\n",
        "    a: 'int'\n    b: 'list[int]' = 1\n    c: ClassVar[int] = 3\n    d: int | None = None\n",
        "    a: int = int('3')\n    b: Path = Path('.')\n",
    ],
    ids=["plain", "initvar classvar init kw_only", "factory and kw_only", "quoted and unions", "plain calls"],
)
def test_a_dataclass_is_signed_with_the_init_python_makes(body: str) -> None:
    text = (
        "from dataclasses import dataclass, field, KW_ONLY, InitVar\nfrom typing import ClassVar\n"
        f"from pathlib import Path\n@dataclass\nclass C:\n{body}"
    )
    params, signed, marks = _signed(text, "C")
    assert (params, signed, marks) == (_cpython(text, "C"), True, ("dataclass",))


def test_a_dataclass_reads_its_base_dataclasses_fields_first_and_its_flags() -> None:
    text = (
        "import dataclasses\n"
        "@dataclasses.dataclass\nclass B1:\n    x: int\n    y: int = 0\n"
        "@dataclasses.dataclass\nclass B2(B1):\n    z: int = 1\n    x: int = 5\n"
        "@dataclasses.dataclass(kw_only=True)\nclass K:\n    a: int\n"
        "    b: int = dataclasses.field(kw_only=False, default=0)\n"
        "@dataclasses.dataclass(init=False)\nclass N(B1):\n    w: int = 9\n"
        "class Plain:\n    def __init__(self): pass\n"
        "@dataclasses.dataclass\nclass OverPlain(Plain):\n    q: int\n"
    )
    g = graph({"m.py": text})
    for name in ("B2", "K", "N", "OverPlain"):
        held = _symbol(g, name)
        assert (held.params, held.signed) == (_cpython(text, name), True), name


@pytest.mark.parametrize(
    "text",
    [
        "@dataclass\nclass C:\n    a: int\n    def __init__(self, x): pass\n",
        "class New:\n    def __new__(cls, only): return super().__new__(cls)\n@dataclass\nclass C(New):\n    a: int\n",
        "from somewhere import Base\n@dataclass\nclass C(Base):\n    a: int\n",
        "@dataclass\nclass C:\n    a: int\n    if True:\n        b: int\n",
        "def helper(): return field(kw_only=True, default=0)\n"
        "@dataclass\nclass C:\n    a: int = helper()\n    b: int\n",
        "@dataclass(init=FLAG)\nclass C:\n    a: int\n",
        "import functools\n@functools.total_ordering\n@dataclass\nclass C:\n    a: int\n",
        "@dataclass\nclass C:\n    c: ClassVar[int] = 1\n",
        "from typing import ClassVar\n@dataclass\nclass C:\n    c: 'ClassVar[int]' = 1\n",
        "@dataclass(init=False)\nclass C:\n    a: int\n",
    ],
    ids=[
        "its own init",
        "a new up its bases",
        "a base outside",
        "a field under an if",
        "a helper's field",
        "a flag not read",
        "another decorator",
        "classvar unbound",
        "classvar quoted",
        "no init made",
    ],
)
def test_a_dataclass_whose_init_is_not_read_is_unsigned(text: str) -> None:
    """Each against CPython 3.14: its own `__init__` is kept; a base's `__new__` runs first (TypeError); a base
    outside, or a field under a statement, may add fields; a helper's `field(kw_only=True)` moves its field; a flag not
    read; another decorator may make another class; `ClassVar` not imported reads as a field, and a quoted one as a
    field only under `from __future__ import annotations` (probed); `init=False` with no base's made `__init__` runs
    `object`'s."""
    params, signed, marks = _signed(f"from dataclasses import dataclass, field\n{text}", "C")
    assert not signed and params == () and "dataclass" in marks


def test_a_dataclass_over_generic_or_abc_is_signed() -> None:
    text = (
        "import abc\nfrom dataclasses import dataclass\nfrom typing import Generic, TypeVar\nT = TypeVar('T')\n"
        "@dataclass\nclass G(Generic[T], abc.ABC):\n    v: int\n"
    )
    assert _signed(text, "G") == (_cpython(text, "G"), True, ("dataclass",))


# A NamedTuple


def test_a_namedtuple_is_signed_positional_or_by_keyword() -> None:
    text = "from typing import NamedTuple\nclass P(NamedTuple):\n    x: int\n    y: int = 0\n"
    assert _signed(text, "P") == (_cpython(text, "P"), True, ("namedtuple",))


@pytest.mark.parametrize(
    "body",
    ["    x: int\n    c: ClassVar[int] = 3\n", "    x: int\n    def __init__(self, *a): pass\n"],
    ids=["a classvar", "its own init"],
)
def test_a_namedtuple_not_read_is_unsigned(body: str) -> None:
    """CPython 3.14: a `ClassVar` makes the class raise TypeError as it is made; Python calls an `__init__` too."""
    text = f"from typing import ClassVar, NamedTuple\nclass P(NamedTuple):\n{body}"
    assert _signed(text, "P")[1:] == (False, ("namedtuple",))


def test_a_plain_subclass_of_a_namedtuple_or_a_dataclass_is_unsigned() -> None:
    """A limit, named: its call runs the base's made method, which a class of no maker of its own is not read for."""
    text = (
        "from dataclasses import dataclass\nfrom typing import NamedTuple\n"
        "class P(NamedTuple):\n    x: int\nclass Q(P):\n    pass\n"
        "@dataclass\nclass D:\n    a: int\nclass E(D):\n    pass\n"
    )
    g = graph({"m.py": text})
    assert [(_symbol(g, name).signed, _symbol(g, name).marks) for name in ("Q", "E")] == [(False, ()), (False, ())]


# A pydantic model (pydantic 2.14, probed: tests/../schema4 probes)

MODEL = "from typing import Annotated, ClassVar, Optional\nfrom pydantic import BaseModel, ConfigDict, Field\n"


def test_a_pydantic_model_takes_every_field_by_keyword_and_any_other_unless_forbidden() -> None:
    """pydantic 2.14: `M(1)` raises TypeError; `M(a=1, c=None, e=2, z=9)` runs, `z` ignored; `Optional` with no default
    is required in 2 and not in 1, so read as defaulted; `Field(...)` is required, `Field(3)` and `Annotated[int,
    Field(default=4)]` are not; a `ClassVar` and a private `_p` are no fields."""
    text = (
        f"{MODEL}class M(BaseModel):\n    a: int\n    b: str = 'x'\n    c: Optional[int]\n    d: int | None = None\n"
        "    e: int = Field(...)\n    f: int = Field(3)\n    g: Annotated[int, Field(default=4)]\n"
        "    h: ClassVar[int] = 1\n    _p: int = 0\n"
    )
    assert _signed(text, "M") == (("*", "a", "b=", "c=", "d=", "e", "f=", "g=", "**data"), True, ("pydantic",))


@pytest.mark.parametrize(
    "config",
    [
        "    model_config = ConfigDict(extra='forbid')\n",
        "    model_config = {'extra': 'forbid'}\n",
    ],
)
def test_a_pydantic_model_that_forbids_extra_takes_its_fields_alone(config: str) -> None:
    """pydantic 2.14: an unknown keyword raises ValidationError, from a class keyword, a `ConfigDict`, a dict or a
    base's configuration."""
    assert _signed(f"{MODEL}class F(BaseModel):\n{config}    a: int\n", "F")[:2] == (("*", "a"), True)
    files = {
        "base.py": f"{MODEL}class F(BaseModel, extra='forbid'):\n    a: int\n",
        "m.py": "from base import F\nclass Sub(F):\n    b: int = 0\n",
    }
    held = _symbol(graph(files), "Sub")
    assert (held.params, held.signed, held.marks) == (("*", "a", "b="), True, ("pydantic",))


@pytest.mark.parametrize(
    "text",
    [
        "class A(BaseModel):\n    a: int = Field(alias='aa')\n",
        "class A(BaseModel):\n    model_config = ConfigDict(alias_generator=str.upper)\n    a: int\n",
        "from pydantic import model_validator\nclass A(BaseModel):\n    a: int\n"
        "    @model_validator(mode='before')\n    @classmethod\n    def fill(cls, data): return data\n",
        "class A(BaseModel):\n    a: int\n    class Config:\n        extra = 'forbid'\n",
        "class A(BaseModel):\n    model_config = CONFIG\n    a: int\n",
        "class Mixin:\n    z: int = 0\nclass A(BaseModel, Mixin):\n    a: int\n",
        "class A(BaseModel):\n    a: int\n    def __init__(self, x, **data): super().__init__(a=x, **data)\n",
        "from pydantic.v1 import BaseModel as V1\nclass A(V1):\n    a: int\n",
        "def made(): return Field(alias='aa')\nclass A(BaseModel):\n    a: int = made()\n",
    ],
    ids=[
        "an alias",
        "an alias generator",
        "a before validator",
        "a class config",
        "a config not read",
        "a mixin's annotation",
        "its own init",
        "pydantic 1",
        "a helper's field",
    ],
)
def test_a_pydantic_model_whose_init_is_not_read_is_unsigned(text: str) -> None:
    """pydantic 2.14: an alias names a field otherwise (`A(a=1)` raises, `A(aa=1)` runs); a before validator may fill
    any field (`V()` runs with `a` given by it); a plain mixin's annotation is a field; its own `__init__` runs."""
    params, signed, marks = _signed(f"{MODEL}{text}", "A")
    assert (params, signed, marks) == ((), False, ("pydantic",))


def test_an_after_validator_and_generic_keep_a_model_signed() -> None:
    text = (
        f"{MODEL}from typing import Generic, TypeVar\nfrom pydantic import model_validator\nT = TypeVar('T')\n"
        "class G(BaseModel, Generic[T]):\n    v: T\n"
        "    @model_validator(mode='after')\n    def check(self): return self\n"
    )
    assert _signed(text, "G") == (("*", "v", "**data"), True, ("pydantic",))


def test_a_protocol_is_marked_and_a_class_of_no_maker_unsigned() -> None:
    text = "from typing import Protocol\nclass P(Protocol):\n    def m(self) -> int: ...\nclass C:\n    pass\n"
    assert [_signed(text, name) for name in ("P", "C")] == [((), False, ("protocol",)), ((), False, ())]


def test_a_class_s_marks_and_params_are_its_own_by_its_file_s_bindings() -> None:
    """A local `dataclass` decorator is no mark, and its class is unsigned."""
    text = "def dataclass(cls): return cls\n@dataclass\nclass C:\n    a: int\n"
    assert _signed(text, "C") == ((), False, ())


def test_a_method_with_a_parameter_python_mangles_is_unsigned() -> None:
    """CPython 3.14: `def m(self, __v)` in `class C` takes `_C__v` (`inspect.signature`), so a keyword written
    outside the class is not what it takes (the corpus of 0.5.0: annotated_types, pydantic's v1 validators)."""
    text = "class C:\n    def m(self, __v): pass\n    def n(self, __v__): pass\ndef f(__v): pass\n"
    g = graph({"m.py": text})
    assert [(_symbol(g, name).signed) for name in ("C.m", "C.n", "f")] == [False, True, True]
    assert _cpython(text, "C.m") == ("self", "_C__v")


@pytest.mark.parametrize(
    "text",
    [
        "import sys\nif sys.version_info >= (3, 13):\n    from typing import ParamSpec\nelse:\n    class ParamSpec:\n"
        "        def __init__(self, name): pass\n",
        "try:\n    from other import ParamSpec\nexcept ImportError:\n    class ParamSpec:\n"
        "        def __init__(self, name): pass\n",
        "ParamSpec = object\nif ParamSpec is None:\n    class ParamSpec:\n        def __init__(self, name): pass\n",
        "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    class ParamSpec:\n"
        "        def __init__(self, name): pass\n",
    ],
    ids=["an import in another branch", "an import it falls back from", "an assignment first", "type checking"],
)
def test_a_method_of_a_class_that_may_not_be_the_one_that_runs_is_unsigned(text: str) -> None:
    """The corpus of 0.5.0, against CPython 3.14: typing_extensions' `ParamSpec`, httpcore's `AnyIOBackend` and cffi's
    `NativeIO` each ran another's methods than the class kept; one under `TYPE_CHECKING` never runs."""
    g = graph({"m.py": text})
    assert [one.signed for one in g.symbols if one.qualname == "ParamSpec.__init__"] == [False]


def test_a_method_of_a_class_another_metaclass_makes_is_unsigned_abcmeta_s_is_not() -> None:
    """CPython 3.14: pygments' `LexerMeta` makes `analyse_text` a static method; `EnumType` calls a member's
    `__new__` its own way (`codes(200)` with `def __new__(cls, value, phrase)`); `ABCMeta` changes no signature."""
    text = (
        "import abc, enum\n"
        "class Meta(type):\n    pass\n"
        "class Base(metaclass=Meta):\n    pass\n"
        "class Lexer(Base):\n    def analyse_text(text): pass\n"
        "class Codes(enum.IntEnum):\n    def __new__(cls, value, phrase): pass\n"
        "class Shape(metaclass=abc.ABCMeta):\n    def area(self): pass\n"
    )
    g = graph({"m.py": text})
    held = {name: _symbol(g, name).signed for name in ("Lexer.analyse_text", "Codes.__new__", "Shape.area")}
    assert held == {"Lexer.analyse_text": False, "Codes.__new__": False, "Shape.area": True}


def test_a_quoted_none_admits_none_in_a_union_never_beside_a_bar() -> None:
    """Review round 1 of 0.5.0, one rule with uses.py's `_declared`: a pydantic field `Union[int, "None"]` with no
    default reads as defaulted, as `Optional` does (pydantic 2.14 requires it: a missed break, never a false one);
    `int | "None"` is no union with None, as evaluating it raises TypeError (pydantic refuses the class)."""
    assert sign._optional(ast.parse("x: Union[int, 'None']").body[0].annotation)  # type: ignore[attr-defined]
    assert not sign._optional(ast.parse("x: int | 'None'").body[0].annotation)  # type: ignore[attr-defined]


def test_a_dataclass_over_a_plain_class_here_whose_base_is_outside_is_unsigned() -> None:
    """Review round 2 of 0.5.0, against CPython 3.14: `class Mid(LibDC)` here, `LibDC` a dataclass outside the
    repository, passes its fields on (`inspect.signature(D)` is `(a, x)`, and `D(a=1, x=2)` runs), which no reading here
    sees: a class up the method order with a base outside, but `typing.Generic`, `abc.ABC` and `typing.Protocol`, which
    pass nothing (annotated_types' `Interval` below its `GroupedMetadata(Protocol)`), leaves it unsigned."""
    text = (
        "from dataclasses import dataclass\nfrom typing import Generic, TypeVar\nfrom outside_lib import LibDC\n"
        "T = TypeVar('T')\n"
        "class Mid(LibDC):\n    pass\n@dataclass\nclass D(Mid):\n    x: int\n"
        "class Neutral(Generic[T]):\n    pass\n@dataclass\nclass N(Neutral[int]):\n    x: int\n"
        "from typing import Protocol\nclass P(Protocol):\n    pass\n@dataclass\nclass Q(P):\n    x: int\n"
    )
    g = graph({"m.py": text})
    held = [(_symbol(g, name).params, _symbol(g, name).signed) for name in ("D", "N", "Q")]
    assert held == [((), False), (("x",), True), (("x",), True)]


def test_a_dataclass_field_redeclared_a_classvar_leaves_the_made_init_and_stays_out_below() -> None:
    """Review round 2 of 0.5.0: a subclass's `a: ClassVar[int]` over a base's field `a` takes it out of the `__init__`
    CPython 3.14 makes (`Shadow(seed=1)` runs), and out of each subclass's below it, until one declares it a field
    again, in its first place."""
    text = (
        "from dataclasses import dataclass, InitVar\nfrom typing import ClassVar\n"
        "@dataclass\nclass Base:\n    a: int\n    seed: InitVar[int] = 0\n"
        "@dataclass\nclass Shadow(Base):\n    a: ClassVar[int] = 5\n"
        "@dataclass\nclass Further(Shadow):\n    b: int = 0\n"
        "@dataclass\nclass Again(Shadow):\n    a: int = 7\n"
    )
    g = graph({"m.py": text})
    for name in ("Shadow", "Further", "Again"):
        held = _symbol(g, name)
        assert (held.params, held.signed) == (_cpython(text, name), True), name
