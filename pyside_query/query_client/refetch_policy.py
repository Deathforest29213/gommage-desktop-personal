import asyncio
import random
import time
from collections.abc import Callable, Iterable
from typing import TYPE_CHECKING, ClassVar, Coroutine, Generic, TypeVar, Unpack, cast

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Slot
from PySide6.QtWidgets import QApplication, QWidget

from pyside_query.query_client.keys import Key
from pyside_query.query_client.utils import RefetchPolicyOptions, _is_transient

KeyProvider = Callable[[], Key | Iterable[Key]]
RevalidateFn = Callable[[Key], Coroutine[object, object, object | None]]
ShouldRevalidateFn = Callable[[Key], bool]

if TYPE_CHECKING:
    from pyside_query.query_client import QueryClient


class _WindowRefetchFilter(QObject):
    def __init__(
        self,
        key_provider: KeyProvider,
        revalidate: RevalidateFn,
        *,
        should_revalidate: ShouldRevalidateFn | None = None,
        events: Iterable[QEvent.Type] | None = None,
        cooldown_ms: int = 250,
    ):
        super().__init__()
        self._key_provider = key_provider
        self._revalidate = revalidate
        self._should_revalidate = should_revalidate
        self._events = set(events or (QEvent.Type.WindowActivate,))
        self._cooldown_ms = cooldown_ms
        self._last = 0.0

    def _normalize_keys(self) -> list[Key]:
        provider_keys = self._key_provider()
        if not provider_keys:
            return []
        if isinstance(provider_keys, Key):
            sequence = [provider_keys]
        else:
            try:
                sequence = list(provider_keys)
            except TypeError:
                sequence = [cast(Key, provider_keys)]
        seen: set[Key] = set()
        keys: list[Key] = []
        for key in sequence:
            if not key:
                continue
            if key not in seen:
                seen.add(key)
                keys.append(key)
        return keys

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        if event.type() in self._events:
            now = time.monotonic()
            if (now - self._last) * 1000 >= self._cooldown_ms:
                self._last = now
                for key in self._normalize_keys():
                    if self._should_revalidate is not None and not self._should_revalidate(key):
                        continue
                    asyncio.create_task(self._revalidate(key))
        return False


T = TypeVar("T")


class RefetchPolicy(Generic[T], QObject):
    _instance: ClassVar["RefetchPolicy[object] | None"] = None

    def __init__(
        self,
        query_client: "QueryClient[T]",
        *,
        base_delay: float = 1.0,
        max_delay: float = 30.0,
        jitter: float = 0.25,
        parent: QObject | None = None,
    ):
        super().__init__(parent)
        self.query_client = query_client
        self.base_delay = base_delay
        self.max_delay = max_delay
        self.jitter = jitter
        self._shutting_down = False
        self._app_keys: set[str] = set()
        self._attempts: dict[str, int] = {}
        self._timers: dict[str, QTimer] = {}

        self._app = QApplication.instance()
        if isinstance(self._app, QApplication):
            self._app.applicationStateChanged.connect(self._on_app_state)

        query_client.updated.connect(self._on_query_updated)
        query_client.failed.connect(self._on_query_failed)

    @classmethod
    def init(
        cls: "type[RefetchPolicy[T]]",
        query_client: "QueryClient[T]",
        **kwargs: Unpack[RefetchPolicyOptions],
    ) -> None:
        if cls._instance is None:
            inst = cls(query_client, **kwargs)
            cls._instance = cast("RefetchPolicy[object]", inst)
        else:
            inst = cast("RefetchPolicy[T]", cls._instance)
            if inst.query_client is not query_client:
                try:
                    inst.query_client.updated.disconnect(inst._on_query_updated)
                    inst.query_client.failed.disconnect(inst._on_query_failed)
                except Exception:
                    pass
                inst.query_client = query_client
                query_client.updated.connect(inst._on_query_updated)
                query_client.failed.connect(inst._on_query_failed)

    @classmethod
    def instance(cls: "type[RefetchPolicy[T]]") -> "RefetchPolicy[T]":
        if cls._instance is None:
            raise RuntimeError(
                "RefetchPolicy.instance() used before RefetchPolicy.init(query_client)"
            )
        return cast("RefetchPolicy[T]", cls._instance)

    def watch_app_key(self, key: str) -> None:
        if self._shutting_down:
            return
        self._app_keys.add(key)

    def watch_window(
        self,
        widget: QWidget,
        key_provider: KeyProvider,
        *,
        events: Iterable[QEvent.Type] | None = None,
        cooldown_ms: int = 250,
    ) -> None:
        if self._shutting_down:
            return
        _filter = _WindowRefetchFilter(
            key_provider,
            self.query_client.revalidate,
            should_revalidate=self.query_client.should_revalidate,
            events=events,
            cooldown_ms=cooldown_ms,
        )
        _filter.setParent(widget)
        widget.installEventFilter(_filter)

    @Slot(Qt.ApplicationState)
    def _on_app_state(self, state: Qt.ApplicationState) -> None:
        if self._shutting_down:
            return
        if state == Qt.ApplicationState.ApplicationActive:
            for key in list(self._app_keys):
                if not self.query_client.should_revalidate(key):
                    continue
                asyncio.create_task(self.query_client.revalidate(key))

    @Slot(str, object)
    def _on_query_updated(self, key: str, _data: object) -> None:
        if self._shutting_down:
            return
        self._attempts.pop(key, None)
        timer = self._timers.pop(key, None)
        if timer:
            timer.stop()
            timer.deleteLater()

    @Slot(str, object)
    def _on_query_failed(self, key: str, error: object) -> None:
        if self._shutting_down:
            return
        should_retry, retry_after = _is_transient(error)
        if not should_retry:
            return
        if key in self._timers:
            return

        attempt = self._attempts.get(key, 0)
        if retry_after is not None:
            base = min(float(retry_after), self.max_delay)
        else:
            base = min(self.base_delay * (2**attempt), self.max_delay)

        jitter_span = base * self.jitter
        delay = max(0.0, base + random.uniform(-jitter_span, jitter_span))

        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.setInterval(int(delay * 1000))
        timer.timeout.connect(lambda k=key: self._retry_now(k))
        self._timers[key] = timer
        self._attempts[key] = attempt + 1
        timer.start()

    def _retry_now(self, key: str) -> None:
        if self._shutting_down:
            return
        timer = self._timers.pop(key, None)
        if timer:
            timer.stop()
            timer.deleteLater()
        asyncio.create_task(self.query_client.revalidate(key))

    def shutdown(self) -> None:
        if self._shutting_down:
            return
        self._shutting_down = True
        for timer in self._timers.values():
            try:
                timer.stop()
                timer.deleteLater()
            except Exception:
                pass
        self._timers.clear()
        self._attempts.clear()
        self._app_keys.clear()
        if isinstance(self._app, QApplication):
            try:
                self._app.applicationStateChanged.disconnect(self._on_app_state)
            except Exception:
                pass
        try:
            self.query_client.updated.disconnect(self._on_query_updated)
        except Exception:
            pass
        try:
            self.query_client.failed.disconnect(self._on_query_failed)
        except Exception:
            pass
        shutdown = getattr(self.query_client, "shutdown", None)
        if callable(shutdown):
            shutdown()

    @classmethod
    def shutdown_instance(cls) -> None:
        inst = cls._instance
        if inst is None:
            return
        inst.shutdown()
