from __future__ import annotations

from datetime import datetime

from data_platform.keys.notifications import NotificationKey
from data_platform.services.offline.notifications import (
    get_notification_unread_count as get_notification_unread_count_local,
)
from data_platform.services.offline.notifications import (
    list_notifications as list_notifications_local,
)
from data_platform.services.offline.notifications import (
    mark_all_notifications_read as mark_all_notifications_read_local,
)
from data_platform.services.offline.notifications import (
    mark_notification_read as mark_notification_read_local,
)
from data_platform.services.online.notifications import (
    get_notification_unread_count,
    list_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)
from data_platform.types.data_models import (
    NotificationData,
    NotificationListData,
    NotificationUnreadCountData,
)
from data_platform.types.notifications import NotificationItemResponse
from pyside_query import InfiniteQuery, Mutation, Query, use_infinite_query, use_mutation, use_query
from store.license_store import LicenseStore


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    return datetime.fromisoformat(normalized)


def _map_notification(item: NotificationItemResponse) -> NotificationData:
    return NotificationData(
        id=item["id"],
        created_at=_parse_datetime(item["created_at"]) or datetime.now(),
        kind=item["kind"],
        severity=item["severity"],
        title=item["title"],
        body=item["body"],
        entity_type=item.get("entity_type"),
        entity_id=item.get("entity_id"),
        location_id=item.get("location_id"),
        primary_action=item.get("primary_action"),
        action_context=dict(item.get("action_context") or {})
        if isinstance(item.get("action_context"), dict)
        else None,
        unread=bool(item.get("unread")),
        read_at=_parse_datetime(item.get("read_at")),
        metadata=dict(item.get("metadata") or {}),
    )


def use_notifications_query(
    *,
    status: str = "all",
    limit: int = 20,
    offset: int = 0,
) -> InfiniteQuery[NotificationListData, NotificationData, int]:
    key = NotificationKey.list(status=status, limit=limit)

    async def _fetch_page(next_offset: int) -> NotificationListData:
        if LicenseStore.is_local_license():
            payload = list_notifications_local(status=status, limit=limit, offset=next_offset)
        else:
            payload = await list_notifications(status=status, limit=limit, offset=next_offset)
        return NotificationListData(
            items=[_map_notification(item) for item in payload["items"]],
            total=int(payload["total"]),
            unread=int(payload["unread"]),
        )

    return use_infinite_query(
        base_key=key,
        fetch_page=_fetch_page,
        get_next_page_param=lambda _page, pages: (
            sum(len(page.items) for page in pages)
            if pages and sum(len(page.items) for page in pages) < pages[0].total
            else None
        ),
        initial_page_param=offset,
        items_selector=lambda page: page.items,
    )


def use_notification_unread_count_query() -> Query[NotificationUnreadCountData]:
    key = NotificationKey.unread_count()

    async def _fetch() -> NotificationUnreadCountData:
        if LicenseStore.is_local_license():
            payload = get_notification_unread_count_local()
        else:
            payload = await get_notification_unread_count()
        return NotificationUnreadCountData(unread=int(payload["unread"]))

    return use_query(key=key, fetcher=_fetch)


def use_mark_notification_read_mutation() -> Mutation[object, str]:
    async def _mutate(notification_id: str) -> object:
        if LicenseStore.is_local_license():
            return mark_notification_read_local(notification_id)
        return await mark_notification_read(notification_id)

    return use_mutation(
        mutate_fn=_mutate,
        invalidate=lambda _notification_id: [
            NotificationKey.list(),
            NotificationKey.unread_count(),
        ],
    )


def use_mark_all_notifications_read_mutation() -> Mutation[object, None]:
    async def _mutate(_: None) -> object:
        if LicenseStore.is_local_license():
            return mark_all_notifications_read_local()
        return await mark_all_notifications_read()

    return use_mutation(
        mutate_fn=_mutate,
        invalidate=lambda _value: [NotificationKey.list(), NotificationKey.unread_count()],
    )


__all__ = [
    "use_notifications_query",
    "use_notification_unread_count_query",
    "use_mark_notification_read_mutation",
    "use_mark_all_notifications_read_mutation",
]
