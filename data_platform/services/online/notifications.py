from collections.abc import Mapping
from typing import cast

from data_platform import endpoints
from data_platform.services import auth_session
from data_platform.types.notifications import (
    NotificationListResponse,
    NotificationReadResponse,
    NotificationUnreadCountResponse,
)
from pyside_query.adapters import requests_async_adapter


def _filter_none(params: Mapping[str, str | None]) -> dict[str, str]:
    return {key: value for key, value in params.items() if value is not None}


@requests_async_adapter()
def list_notifications(
    *,
    status: str = "all",
    limit: int = 50,
    offset: int = 0,
) -> NotificationListResponse:
    query = _filter_none(
        {
            "status": status,
            "limit": str(limit),
            "offset": str(offset),
        }
    )
    response = auth_session.get(endpoints.list_notifications.get_url(query))
    response.raise_for_status()
    return cast(NotificationListResponse, response.json())


@requests_async_adapter()
def get_notification_unread_count() -> NotificationUnreadCountResponse:
    response = auth_session.get(endpoints.notification_unread_count.get_url())
    response.raise_for_status()
    return cast(NotificationUnreadCountResponse, response.json())


@requests_async_adapter()
def mark_notification_read(notification_id: str) -> NotificationReadResponse:
    response = auth_session.post(
        endpoints.mark_notification_read.get_url({"notification_id": notification_id})
    )
    response.raise_for_status()
    return cast(NotificationReadResponse, response.json())


@requests_async_adapter()
def mark_all_notifications_read() -> NotificationUnreadCountResponse:
    response = auth_session.post(endpoints.mark_all_notifications_read.get_url())
    response.raise_for_status()
    return cast(NotificationUnreadCountResponse, response.json())


__all__ = [
    "list_notifications",
    "get_notification_unread_count",
    "mark_notification_read",
    "mark_all_notifications_read",
]
