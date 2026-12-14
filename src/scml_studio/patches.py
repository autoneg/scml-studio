"""Small runtime fixes needed for checkpointing worlds.

negmas' `Adapter.__getattr__` forwards every missing attribute to `self._obj`. While
unpickling, `_obj` does not exist yet, so the lookup of `_obj` itself recurses until
Python gives up, and no checkpointed world (OneShot or Std) can be loaded. We guard
dunder names and `_obj`. The same one-line fix belongs upstream in
`negmas/situated/adapter.py`; once it is there this patch is a no-op.
"""

from __future__ import annotations

_applied = False


def apply() -> None:
    global _applied
    if _applied:
        return
    from negmas.situated.adapter import Adapter

    original = Adapter.__getattr__

    def __getattr__(self, attr):  # noqa: N807
        if attr == "_obj" or (attr.startswith("__") and attr.endswith("__")):
            raise AttributeError(attr)
        return original(self, attr)

    Adapter.__getattr__ = __getattr__  # type: ignore[method-assign]
    _applied = True
