"""Application version metadata."""

APP_VERSION = "0.0.4"


def get_app_version() -> str:
    """Return the semantic version string for the desktop client."""
    return APP_VERSION


__all__ = ["APP_VERSION", "get_app_version"]
