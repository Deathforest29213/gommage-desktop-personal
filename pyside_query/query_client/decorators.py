from collections.abc import Callable, Iterable
from types import new_class
from typing import Protocol, TypeVar, cast, overload

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QWidget

from pyside_query.query_client import Key
from pyside_query.query_client.refetch_policy import RefetchPolicy

C = TypeVar("C", bound=QObject)


class _InitProto(Protocol):
    def __call__(self, __self: object, *args: object, **kwargs: object) -> None: ...


@overload
def refetch_on_focus(cls: type[C]) -> type[C]: ...


@overload
def refetch_on_focus(
    *, events: Iterable[QEvent.Type] | None = ..., cooldown_ms: int = 250
) -> Callable[[type[C]], type[C]]: ...


def refetch_on_focus(
    cls: type[C] | None = None,
    *,
    events: Iterable[QEvent.Type] | None = None,
    cooldown_ms: int = 250,
) -> type[C] | Callable[[type[C]], type[C]]:
    def _apply(target: type[C]) -> type[C]:
        orig_init = cast(_InitProto, target.__init__)

        def __init__(self: QWidget, *args: object, **kwargs: object) -> None:
            orig_init(self, *args, **kwargs)
            if getattr(self, "_refetch_filter_installed", False):
                return

            policy: RefetchPolicy[object] = RefetchPolicy.instance()

            def provider() -> Key | Iterable[Key]:
                queries_obj: object = getattr(self, "queries", None)
                if isinstance(queries_obj, Iterable):
                    keys: list[Key] = []
                    for q in queries_obj:
                        key_obj: object = getattr(q, "key", None)
                        if isinstance(key_obj, Key) and key_obj:
                            keys.append(key_obj)
                    if keys:
                        return keys

                query_obj: object = getattr(self, "query", None)
                if query_obj is not None:
                    key_obj2: object = getattr(query_obj, "key", None)
                    if isinstance(key_obj2, Key) and key_obj2:
                        return [key_obj2]

                for name in ("key_for_current", "get_query_key"):
                    m_obj: object = getattr(self, name, None)
                    if callable(m_obj):
                        res: object = m_obj()
                        if isinstance(res, Key):
                            return res
                        if isinstance(res, Iterable):
                            return cast(Iterable[Key], res)

                qk_obj: object = getattr(self, "query_key", None)
                if callable(qk_obj):
                    res2: object = qk_obj()
                    if isinstance(res2, Key):
                        return res2
                    if isinstance(res2, Iterable):
                        return cast(Iterable[Key], res2)
                elif isinstance(qk_obj, Key):
                    return qk_obj
                elif isinstance(qk_obj, Iterable):
                    return cast(Iterable[Key], qk_obj)

                prop_obj: object = self.property("queryKey")
                if callable(prop_obj):
                    res3: object = prop_obj()
                    if isinstance(res3, Key):
                        return res3
                    if isinstance(res3, Iterable):
                        return cast(Iterable[Key], res3)
                elif isinstance(prop_obj, Key):
                    return prop_obj
                elif isinstance(prop_obj, Iterable):
                    return cast(Iterable[Key], prop_obj)

                raise RuntimeError(
                    f"{type(self).__name__}: no query key source found. "
                    "Provide self.query(.key), self.queries, key_for_current(), "
                    "get_query_key(), query_key, or set 'queryKey' property."
                )

            policy.watch_window(self, provider, events=events, cooldown_ms=cooldown_ms)
            setattr(self, "_refetch_filter_installed", True)

        def _exec(ns: dict[str, object]) -> None:
            ns["__init__"] = __init__

        new_cls = new_class(f"{target.__name__}Refetch", (target,), {}, _exec)
        return cast(type[C], new_cls)

    return _apply if cls is None else _apply(cls)
