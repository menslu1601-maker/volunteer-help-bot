from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    AccountKind,
    CheckIn,
    NotificationKind,
    RatingLedger,
    User,
)
from app.services.notification_service import enqueue_notification


def level_from_score(score: int) -> int:
    if score < 500:
        return 1
    if score < 1000:
        return 2
    if score < 2000:
        return 3
    return 4


def level_title(level: int) -> str:
    return {1: "Новичок", 2: "Активист", 3: "Наставник", 4: "Амбассадор"}.get(level, str(level))


async def apply_rating_delta(
    session: AsyncSession,
    *,
    user_id: int,
    delta: int,
    reason: str,
    ref_type: str | None = None,
    ref_id: int | None = None,
) -> None:
    session.add(
        RatingLedger(
            user_id=user_id,
            delta=delta,
            reason=reason,
            ref_type=ref_type,
            ref_id=ref_id,
        )
    )


async def get_user_rating(session: AsyncSession, user_id: int) -> int:
    stmt = select(func.coalesce(func.sum(RatingLedger.delta), 0)).where(RatingLedger.user_id == user_id)
    result = await session.execute(stmt)
    return int(result.scalar_one())


async def maybe_notify_level_up(session: AsyncSession, *, user_id: int) -> None:
    u = await session.get(User, user_id)
    if not u:
        return
    score = await get_user_rating(session, user_id)
    new_level = level_from_score(score)
    if new_level > u.level_notified_up_to:
        u.level_notified_up_to = new_level
        await enqueue_notification(
            session,
            user_id=u.id,
            chat_id=u.telegram_id,
            kind=NotificationKind.level_up,
            payload={
                "text": (
                    f"Поздравляем! Новый уровень: {new_level} — {level_title(new_level)}.\n"
                    f"Ваш рейтинг: {score} баллов."
                )
            },
            scheduled_at=datetime.now(timezone.utc),
        )


async def rating_rank_among_helpers(session: AsyncSession, *, user_id: int) -> tuple[int, int]:
    my = await get_user_rating(session, user_id)
    subq = (
        select(RatingLedger.user_id.label("uid"), func.sum(RatingLedger.delta).label("total"))
        .join(User, User.id == RatingLedger.user_id)
        .where(User.account_kind == AccountKind.helper)
        .group_by(RatingLedger.user_id)
    ).subquery()
    higher = await session.scalar(select(func.count()).select_from(subq).where(subq.c.total > my))
    total = await session.scalar(select(func.count()).select_from(subq))
    rank = int(higher or 0) + 1
    return rank, int(total or 0)


async def recent_rating_ops(session: AsyncSession, *, user_id: int, limit: int = 5) -> list[RatingLedger]:
    stmt = (
        select(RatingLedger)
        .where(RatingLedger.user_id == user_id)
        .order_by(RatingLedger.id.desc())
        .limit(limit)
    )
    r = await session.execute(stmt)
    return list(r.scalars().all())


_REASON_RU = {
    "checkin": "смена (чек-ин)",
    "help_request": "заявка о помощи",
    "help_review_pos": "отзыв по заявке",
    "help_review_author": "ваш отзыв",
    "shift_survey": "оценка смены",
    "late_cancel": "поздняя отмена",
}


def format_ledger_line(row: RatingLedger) -> str:
    ru = _REASON_RU.get(row.reason, row.reason)
    sign = "+" if row.delta >= 0 else ""
    return f"{sign}{row.delta} — {ru}"


async def count_shifts_completed(session: AsyncSession, *, user_id: int) -> int:
    stmt = select(func.count()).select_from(CheckIn).where(CheckIn.user_id == user_id)
    return int((await session.execute(stmt)).scalar_one())


async def count_shifts_in_period(session: AsyncSession, *, user_id: int, since: datetime) -> int:
    stmt = select(func.count()).select_from(CheckIn).where(
        CheckIn.user_id == user_id,
        CheckIn.checked_in_at >= since,
    )
    return int((await session.execute(stmt)).scalar_one())


async def list_leaderboard(
    session: AsyncSession,
    *,
    limit: int = 10,
    days: int | None = None,
) -> list[tuple[int, str | None, int, int]]:
    since: datetime | None = None
    if days is not None:
        since = datetime.now(timezone.utc) - timedelta(days=days)

    ledger_filters = [User.account_kind == AccountKind.helper]
    if since is not None:
        ledger_filters.append(RatingLedger.created_at >= since)

    subq = (
        select(RatingLedger.user_id.label("uid"), func.sum(RatingLedger.delta).label("total"))
        .join(User, User.id == RatingLedger.user_id)
        .where(*ledger_filters)
        .group_by(RatingLedger.user_id)
    ).subquery()

    stmt = (
        select(User.id, User.display_name, subq.c.total)
        .join(subq, subq.c.uid == User.id)
        .order_by(subq.c.total.desc())
        .limit(limit)
    )
    rows = (await session.execute(stmt)).all()
    out: list[tuple[int, str | None, int, int]] = []
    for uid, name, total in rows:
        if since is not None:
            shifts = await count_shifts_in_period(session, user_id=uid, since=since)
        else:
            shifts = await count_shifts_completed(session, user_id=uid)
        out.append((uid, name, int(total or 0), shifts))
    return out


async def achievement_lines(session: AsyncSession, *, user_id: int) -> list[str]:
    settings = get_settings()
    score = await get_user_rating(session, user_id)
    shifts = await count_shifts_completed(session, user_id=user_id)
    lines: list[str] = []
    if shifts >= 1:
        lines.append("Первая смена")
    if score >= settings.rating_points_shift * 5:
        lines.append("5+ смен (по баллам)")
    month_ago = datetime.now(timezone.utc) - timedelta(days=30)
    top = await list_leaderboard(session, limit=1, days=30)
    if top and top[0][0] == user_id:
        lines.append("Помощник месяца (топ рейтинга)")
    return lines
