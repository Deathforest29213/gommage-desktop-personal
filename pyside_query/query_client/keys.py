import enum
import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Tuple, Union

from pyside_query.utils import _to_primitive

TokenLike = Union[
    str,
    int,
    float,
    bool,
    None,
    dict[object, object],
    list[object],
    tuple[object],
    enum.Enum,
    date,
    datetime,
]
_DELIM = "\x1f"


def _normalize_token(t: TokenLike) -> str:
    if isinstance(t, (str, int, float, bool)) or t is None:
        return json.dumps(t, separators=(",", ":"), ensure_ascii=False)
    return json.dumps(_to_primitive(t), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


@dataclass(frozen=True)
class Key:
    tokens: Tuple[str, ...]
    wildcard: bool = False

    @classmethod
    def of(cls, *parts: TokenLike) -> "Key":
        return cls(tuple(_normalize_token(p) for p in parts))

    @property
    def id(self) -> str:
        return _DELIM.join(self.tokens)

    def extend(self, *parts: TokenLike) -> "Key":
        if self.wildcard:
            raise ValueError("Cannot extend a master Key")
        return Key(tuple(self.tokens) + tuple(_normalize_token(p) for p in parts))

    def __add__(self, other: "Key") -> "Key":
        return Key(tuple(self.tokens) + tuple(other.tokens))

    @classmethod
    def master(cls) -> "Key":
        return cls((), True)

    @property
    def is_master(self) -> bool:
        return self.wildcard


def k(*parts: TokenLike) -> Key:
    return Key.of(*parts)
