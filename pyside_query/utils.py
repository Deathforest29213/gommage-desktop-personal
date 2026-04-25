import enum
import json
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import date, datetime
from typing import ParamSpec, TypeVar, cast
from urllib.parse import urlencode

from PySide6.QtCore import Slot as QtSlot

API_BASE = "https://api.example.com"

P = ParamSpec("P")
R = TypeVar("R")


def _to_primitive(variable: object) -> object:
    if isinstance(variable, enum.Enum):
        return variable.value
    if isinstance(variable, (datetime, date)):
        return variable.isoformat()
    if isinstance(variable, dict):
        return {k: _to_primitive(v) for k, v in variable.items()}
    if isinstance(variable, (list, tuple, set)):
        return [_to_primitive(x) for x in variable]
    return variable


def _stable_key(prefix: str, params: Mapping[str, object]) -> str:
    prim = _to_primitive(params)
    js = json.dumps(prim, sort_keys=True, separators=(",", ":"))
    return f"{prefix}:{js}"


def _flatten_params(
    params: Mapping[str, object], prefix: str | None = None
) -> list[tuple[str, object]]:
    pairs: list[tuple[str, object]] = []
    for k, v in params.items():
        key = f"{prefix}[{k}]" if prefix else k
        if isinstance(v, Mapping):
            pairs.extend(_flatten_params(v, prefix=key))
        elif isinstance(v, (list, tuple, set)):
            for item in v:
                pairs.append((key, _to_primitive(item)))
        else:
            pairs.append((key, _to_primitive(v)))
    return pairs


def _url(path: str, params: Mapping[str, object]) -> str:
    q = urlencode(_flatten_params(params), doseq=True)
    return f"{API_BASE}{path}?{q}" if q else f"{API_BASE}{path}"


def _now_ms() -> int:
    return int(time.time() * 1000)


def make_idempotency_key(prefix: str = "mut") -> str:
    return f"{prefix}_{_now_ms()}_{uuid.uuid4().hex[:12]}"


def Slot_typed(
    *types: type[object],
    result: type[object] | None = None,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    dec = QtSlot(*types) if result is None else QtSlot(*types, result=result)
    return cast(Callable[[Callable[P, R]], Callable[P, R]], dec)
