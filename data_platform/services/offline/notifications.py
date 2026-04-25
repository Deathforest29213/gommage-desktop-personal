from data_platform.types.notifications import (
    NotificationListResponse,
    NotificationReadResponse,
    NotificationUnreadCountResponse,
)


def list_notifications(
    *,
    status: str = "all",
    limit: int = 50,
    offset: int = 0,
) -> NotificationListResponse:
    _ = (status, limit, offset)
    return NotificationListResponse(items=[], total=0, unread=0)


def get_notification_unread_count() -> NotificationUnreadCountResponse:
    return NotificationUnreadCountResponse(unread=0)


def mark_notification_read(notification_id: str) -> NotificationReadResponse:
    return NotificationReadResponse(id=notification_id, read_at="")


def mark_all_notifications_read() -> NotificationUnreadCountResponse:
    return NotificationUnreadCountResponse(unread=0)
