from pyside_query.query_client.keys import Key, k


class NotificationKey:
    @staticmethod
    def list(
        *,
        status: str = "all",
        limit: int | None = None,
        offset: int | None = None,
    ) -> Key:
        key = k("Notifications").extend({"status": status})
        if limit is not None:
            key = key.extend({"limit": limit})
        if offset is not None:
            key = key.extend({"offset": offset})
        return key

    @staticmethod
    def unread_count() -> Key:
        return k("NotificationsUnreadCount")


__all__ = ["NotificationKey"]
