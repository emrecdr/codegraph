"""A pytest plugin that records which definition each call of a project's own code really ran (`SKILL.md`).

usage: CALLS_ROOT=<project> CALLS_OUT=<calls.json> PYTHONPATH=<this folder> <project's python> -m pytest -p record_calls

Each call instruction in a file under CALLS_ROOT is seen by CPython's `sys.monitoring`, a `with`'s calls of `__enter__`
and `__exit__` among them, and written once for each definition of the project it ran: the caller's file, qualified name
and first line, then the callee's file and qualified name. Standard library alone, as it runs in the project's own
environment."""

from __future__ import annotations

import atexit
import json
import os
import sys
import types
from functools import cache
from pathlib import Path

ROOT = Path(os.environ["CALLS_ROOT"]).resolve()
#: One of the tool ids `sys.monitoring` leaves free: a debugger, coverage and a profiler have their own.
TOOL = 4
#: Each call seen: the caller's code object and the callee's, by id, as a hash of a code object reads its every
#: instruction again (measured: the recorder took over half of the tests' time). Both are held, so that an id is never
#: another's; a class is told by its name and never held, as a test may ask that one is freed.
_seen: dict[tuple[int, int, int | str], tuple[types.CodeType, types.CodeType | None]] = {}
_calls: set[tuple[str, str, int, str, str]] = set()


@cache
def _inside(filename: str) -> str:
    """A code object's file relative to the project; empty for one outside it, or in an environment under it."""
    path = Path(filename)
    if not path.is_absolute() or not path.resolve().is_relative_to(ROOT):
        return ""
    relative = path.resolve().relative_to(ROOT)
    return "" if {".venv", "site-packages"} & set(relative.parts) else relative.as_posix()


@cache
def _lines(code: types.CodeType) -> list[int]:
    """Each instruction's first line, asked once a code object."""
    return [first or 0 for first, *_ in code.co_positions()]


def _under(called: object) -> object:
    """The function or class called, past the method or descriptor around it."""
    while isinstance(called, types.MethodType | staticmethod | classmethod):
        called = called.__func__
    return called


def _callee(called: object) -> tuple[str, str]:
    """The file and qualified name of the function or class called (`_under`); the file empty where it is outside the
    project."""
    if isinstance(called, type):
        module = sys.modules.get(called.__module__)
        return _inside(getattr(module, "__file__", None) or ""), called.__qualname__
    code = getattr(called, "__code__", None)
    if isinstance(code, types.CodeType):
        return _inside(code.co_filename), code.co_qualname
    return "", ""


def _called(code: types.CodeType, offset: int, called: object, _first: object) -> object:
    caller = _inside(code.co_filename)
    if not caller:
        return sys.monitoring.DISABLE
    called = _under(called)  # told apart by what runs: a class's `__dict__` gives a static method itself
    run = getattr(called, "__code__", None)
    run = run if isinstance(run, types.CodeType) else None
    named = f"{called.__module__}.{called.__qualname__}" if isinstance(called, type) else ""
    key = (id(code), offset, id(run) if run is not None else named)
    if key not in _seen:
        _seen[key] = (code, run)
        file, name = _callee(called)
        if file:
            _calls.add((caller, code.co_qualname, _lines(code)[offset // 2], file, name))
    return None


def _write() -> None:
    sys.monitoring.set_events(TOOL, 0)
    Path(os.environ["CALLS_OUT"]).write_text(json.dumps(sorted(_calls)), encoding="utf-8")


sys.monitoring.use_tool_id(TOOL, "record_calls")
sys.monitoring.register_callback(TOOL, sys.monitoring.events.CALL, _called)
sys.monitoring.set_events(TOOL, sys.monitoring.events.CALL)
atexit.register(_write)
