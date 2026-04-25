import json
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

from gui.style.theme import ThemeName
from store import Store
from utils import get_datadir, init_files

_PREFERENCES_FILENAME = "preferences.json"


def _preferences_file() -> Path:
    return get_datadir() / _PREFERENCES_FILENAME


def _load_preferences_payload() -> dict[str, object]:
    path = _preferences_file()
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, json.JSONDecodeError):
        return {}
    if isinstance(raw, dict):
        return {str(key): value for key, value in raw.items()}
    return {}


def _save_preferences_payload(payload: dict[str, object]) -> None:
    init_files()
    path = _preferences_file()
    try:
        with path.open("w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=True, indent=2)
    except OSError:
        pass


def _coerce_theme(raw: object) -> ThemeName:
    if isinstance(raw, str) and raw in {"light", "dark"}:
        return cast(ThemeName, raw)
    return "light"


@dataclass(frozen=True)
class PreferencesState:
    theme: ThemeName = "light"


def _initial_state() -> PreferencesState:
    payload = _load_preferences_payload()
    return PreferencesState(theme=_coerce_theme(payload.get("theme")))


class PreferencesStore:
    _store = Store(_initial_state())

    @classmethod
    def get_state(cls) -> PreferencesState:
        return cls._store.get()

    @classmethod
    def get_theme(cls) -> ThemeName:
        return cls._store.select(lambda state: state.theme)()

    @classmethod
    def set_theme(cls, theme: ThemeName) -> None:
        def _update(state: PreferencesState) -> PreferencesState:
            return replace(state, theme=theme)

        new_state = cls._store.set(_update)
        _save_preferences_payload({"theme": new_state.theme})
