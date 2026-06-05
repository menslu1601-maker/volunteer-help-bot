from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import NotificationJob, NotificationKind, NotificationStatus


async def enqueue_notification(
    session: AsyncSession,
    *,
    user_id: int,
    chat_id: int,
    kind: NotificationKind,
    payload: dict,
    scheduled_at: datetime | None = None,
) -> NotificationJob:
    when = scheduled_at or datetime.now(timezone.utc)
    job = NotificationJob(
        user_id=user_id,
        chat_id=chat_id,
        kind=kind,
        payload=payload,
        scheduled_at=when,
        status=NotificationStatus.pending,
    )
    session.add(job)
    await session.flush()
    return job
