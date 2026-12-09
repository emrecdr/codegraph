"""A lazy index made once, by one thread (`Once`), for each class whose indexes the MCP server's threads ask for:
`Workspace`'s, `Clones`' and `UseIndex`'s. A module of its own, importing none of the package's, so that each of them
takes it: calls.py, which holds `UseIndex`, is imported by workspace.py (the simplify pass over 0.4.1)."""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any, Self, overload


class Once[T]:
    """`functools.cached_property`, made by one thread: the first to ask makes the value under a lock of the
    instance's own for that name, and one that asks meanwhile waits and takes the same value, where `cached_property`,
    with no lock since Python 3.12, let each make its own. The MCP server answers on several threads, and six first
    calls at once each made `calls` and `clones` (the audit of 0.4.0: 1.7 GB against 0.83 GB one after another; the
    UseIndex made four times over two bursts). A lock per name, so two indexes are made at once; and a value made is
    read with none, from the instance's dict, which Python reads before this descriptor, as `cached_property`'s."""

    def __init__(self, make: Callable[[Any], T]) -> None:
        self._make = make
        self._name = make.__name__
        self.__doc__ = make.__doc__

    def __set_name__(self, owner: type, name: str) -> None:
        self._name = name

    @overload
    def __get__(self, instance: None, owner: type | None = None) -> Self: ...
    @overload
    def __get__(self, instance: object, owner: type | None = None) -> T: ...
    def __get__(self, instance: object | None, owner: type | None = None) -> Self | T:
        if instance is None:
            return self
        held = instance.__dict__
        with _lock_of(held, self._name):
            if self._name not in held:
                held[self._name] = self._make(instance)
            return held[self._name]


def _lock_of(held: dict[str, Any], name: str) -> threading.Lock:
    """An instance's lock for `name`, kept in its dict: `setdefault` is one step, so two threads that ask at once take
    the same lock."""
    return held.setdefault(_LOCKS, {}).setdefault(name, threading.Lock())


#: Where an instance keeps its locks (`Once`).
_LOCKS = "_once_locks"
