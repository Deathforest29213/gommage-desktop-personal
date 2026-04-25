from typing import TypedDict


class NotificationItemResponse(TypedDict):
    id: str
    created_at: str
    kind: str
    severity: str
    title: str
    body: str
    entity_type: str | None
    entity_id: str | None
    location_id: int | None
    primary_action: str | None
    action_context: dict[str, object] | None
    unread: bool
    read_at: str | None
    metadata: dict[str, object]


class NotificationListResponse(TypedDict):
    items: list[NotificationItemResponse]
    total: int
    unread: int


class NotificationUnreadCountResponse(TypedDict):
    unread: int


class NotificationReadResponse(TypedDict):
    id: str
    read_at: str
