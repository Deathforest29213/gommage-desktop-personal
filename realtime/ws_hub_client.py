from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Iterable
from contextlib import suppress
from typing import TYPE_CHECKING, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from config import settings
from pyside_query.query_client.keys import k
from pyside_query.query_client.refetch_policy import RefetchPolicy
from store.auth_store import AuthStore

if TYPE_CHECKING:
    from pyside_query.query_client import QueryClient

logger = logging.getLogger(__name__)

_RECONNECT_MIN_SECONDS = 1.0
_RECONNECT_MAX_SECONDS = 15.0


def _resolve_socket_url(base_url: str | None) -> str | None:
    if not base_url:
        return None
    normalized = base_url.strip().rstrip("/")
    if not normalized:
        return None

    lowered = normalized.lower()
    if lowered.startswith("https://"):
        normalized = "wss://" + normalized[8:]
    elif lowered.startswith("http://"):
        normalized = "ws://" + normalized[7:]
    elif not lowered.startswith(("ws://", "wss://")):
        normalized = "wss://" + normalized

    parts = urlsplit(normalized)
    path = parts.path or "/"
    if path == "/":
        path = "/ws/notify"
    return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))


class WsHubRealtimeClient:
    def __init__(
        self,
        *,
        on_event: Callable[[dict[str, object]], None] | None = None,
    ) -> None:
        self._task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._client_id = f"desktop-{uuid.uuid4()}"
        self._on_event = on_event

    def start(self) -> None:
        if self._task is not None and not self._task.done():
            return
        socket_url = _resolve_socket_url(settings.WS_HUB_URL)
        if not socket_url:
            logger.info("WS hub realtime disabled: WS_HUB_URL is not configured")
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._run(socket_url))

    async def stop(self) -> None:
        self._stop_event.set()
        task = self._task
        if task is None:
            return
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
        self._task = None

    async def _run(self, socket_url: str) -> None:
        reconnect_delay = _RECONNECT_MIN_SECONDS
        while not self._stop_event.is_set():
            access_token = AuthStore.get_access_token()
            if not access_token:
                await asyncio.sleep(2.0)
                continue

            try:
                await self._listen(socket_url, access_token)
                reconnect_delay = _RECONNECT_MIN_SECONDS
            except asyncio.CancelledError:
                raise
            except RuntimeError as exc:
                if "no running event loop" in str(exc).lower():
                    break
                logger.warning("WS hub realtime connection failed: %s", exc)
            except Exception as exc:  # pragma: no cover - network/runtime variability
                logger.warning("WS hub realtime connection failed: %s", exc)

            if self._stop_event.is_set():
                break

            await asyncio.sleep(reconnect_delay)
            reconnect_delay = min(reconnect_delay * 2, _RECONNECT_MAX_SECONDS)

    async def _listen(self, socket_url: str, access_token: str) -> None:
        import websockets  # type: ignore[import-not-found]

        url = self._build_connection_url(socket_url, access_token)
        logger.info("Connecting to WS hub")
        async with websockets.connect(url, ping_interval=None) as websocket:
            logger.info("WS hub connected")
            async for raw_message in websocket:
                if self._stop_event.is_set():
                    break
                self._handle_message(raw_message)

    def _build_connection_url(self, socket_url: str, access_token: str) -> str:
        parts = urlsplit(socket_url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query["client_id"] = self._client_id
        query["app"] = "desktop"
        query["token"] = access_token
        return urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
        )

    def _handle_message(self, raw_message: str) -> None:
        try:
            payload = json.loads(raw_message)
        except json.JSONDecodeError:
            logger.debug("Ignoring invalid WS hub payload: %s", raw_message)
            return
        if not isinstance(payload, dict):
            return
        if payload.get("type") == "ping":
            return
        self._invalidate_from_payload(payload)
        if self._on_event is not None:
            try:
                self._on_event(payload)
            except Exception as exc:  # pragma: no cover - UI callback guard
                logger.warning("WS hub event handler failed: %s", exc)

    def _invalidate_from_payload(self, payload: dict[str, object]) -> None:
        channels: set[str] = set()
        invalidate = payload.get("invalidate")
        if isinstance(invalidate, list):
            channels.update(
                value.strip() for value in invalidate if isinstance(value, str) and value.strip()
            )

        message_type = payload.get("type")
        if message_type == "notification.created":
            channels.add("inventory-analytics")
            channels.add("notifications")
        elif message_type in {"attention.updated", "inventory.changed"}:
            channels.add("inventory-analytics")
            channels.add("supply")

        if channels:
            self._invalidate_channels(channels)

    def _invalidate_channels(self, channels: Iterable[str]) -> None:
        query_client: QueryClient[object] = RefetchPolicy.instance().query_client
        for channel in set(channels):
            if channel in {"inventory-analytics", "inventory"}:
                query_client.invalidate(k("InventoryAnalyticsSummary"), refetch=True)
                query_client.invalidate(k("InventoryAnalyticsStartupKpis"), refetch=True)
                query_client.invalidate(k("InventoryAnalyticsStockoutRisk"), refetch=True)
                continue
            if channel == "supply":
                query_client.invalidate(k("SupplyInventory"), refetch=True)
                query_client.invalidate(k("SupplyExpiring"), refetch=True)
                query_client.invalidate(k("SupplyResidues"), refetch=True)
                continue
            if channel == "notifications":
                query_client.invalidate(k("Notifications"), refetch=True)
                query_client.invalidate(k("NotificationsUnreadCount"), refetch=True)
