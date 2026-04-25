"""Authentication helpers."""

from .token_store import TokenBundle, TokenStore

__all__ = [
    "AccessPolicy",
    "TokenBundle",
    "TokenStore",
    "build_access_policy",
    "current_access_policy",
]


def __getattr__(name: str) -> object:
    if name in {"AccessPolicy", "build_access_policy", "current_access_policy"}:
        from .access_policy import AccessPolicy, build_access_policy, current_access_policy

        exports = {
            "AccessPolicy": AccessPolicy,
            "build_access_policy": build_access_policy,
            "current_access_policy": current_access_policy,
        }
        return exports[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
