"""In-app notifications. `type` values match the admin UI tabs: "alert" (needs action),
"message" (conversation), "success", "info". `entity_type`/`entity_id` drive the frontend's
deep links (see src/lib/notificationRouting.ts)."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.enums import NotificationEntity, Role
from app.models import Notification, User


def notify(db: Session, user_ids: Iterable[int | None], *, type: str, title: str, message: str | None = None,
           entity_type: NotificationEntity | None = None, entity_id: int | None = None) -> None:
    for uid in {u for u in user_ids if u}:
        db.add(Notification(user_id=uid, type=type, title=title[:255], message=message,
                            entity_type=entity_type.value if entity_type else None, entity_id=entity_id))


def staff_ids(db: Session, roles: Iterable[Role] = (Role.ADMIN, Role.DISPATCHER)) -> list[int]:
    return list(db.scalars(select(User.id).where(
        User.role.in_([r.value for r in roles]), User.is_active.is_(True), User.is_anonymized.is_(False)
    )))


def notify_staff(db: Session, *, roles: Iterable[Role] = (Role.ADMIN, Role.DISPATCHER), exclude: int | None = None,
                 **kw) -> None:  # noqa: ANN003
    notify(db, [u for u in staff_ids(db, roles) if u != exclude], **kw)
