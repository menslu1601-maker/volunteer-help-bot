from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import (
    HelpRequest,
    HelpRequestReview,
    NotificationKind,
    ShiftReview,
    User,
)
from app.services.notification_service import enqueue_notification
from app.services.rating_service import apply_rating_delta, maybe_notify_level_up


async def schedule_beneficiary_review_prompt(session: AsyncSession, req: HelpRequest) -> None:
    if not req.helper_user_id:
        return
    ben = await session.get(User, req.beneficiary_id)
    if not ben:
        return
    rid = req.id
    await enqueue_notification(
        session,
        user_id=ben.id,
        chat_id=ben.telegram_id,
        kind=NotificationKind.help_review_request,
        payload={
            "text": (
                f"Заявка #{rid} «{req.title}» отмечена выполненной.\n"
                "Поделитесь впечатлением: помог ли вам помощник?"
            ),
            "reply_markup": [
                [
                    {"text": "👍 Помог(ла)", "callback_data": f"hrv:{rid}:1"},
                    {"text": "👎 Не помог(ла)", "callback_data": f"hrv:{rid}:0"},
                ]
            ],
        },
        scheduled_at=datetime.now(timezone.utc),
    )


async def schedule_shift_survey(
    session: AsyncSession,
    *,
    user_id: int,
    slot_id: int,
    event_title: str,
) -> None:
    settings = get_settings()
    u = await session.get(User, user_id)
    if not u:
        return
    when = datetime.now(timezone.utc) + timedelta(seconds=settings.shift_survey_delay_seconds)
    await enqueue_notification(
        session,
        user_id=user_id,
        chat_id=u.telegram_id,
        kind=NotificationKind.shift_survey,
        payload={
            "text": f"Смена «{event_title}» завершена с вашей стороны (чек-ин засчитан).\nКак всё прошло? Оцените от 1 до 5:",
            "reply_markup": [
                [
                    {"text": "⭐1", "callback_data": f"srv:{slot_id}:1"},
                    {"text": "⭐2", "callback_data": f"srv:{slot_id}:2"},
                    {"text": "⭐3", "callback_data": f"srv:{slot_id}:3"},
                    {"text": "⭐4", "callback_data": f"srv:{slot_id}:4"},
                    {"text": "⭐5", "callback_data": f"srv:{slot_id}:5"},
                ]
            ],
        },
        scheduled_at=when,
    )


async def submit_help_request_review(
    session: AsyncSession,
    *,
    help_request_id: int,
    reviewer_user_id: int,
    is_positive: bool,
    comment: str | None = None,
) -> HelpRequestReview:
    settings = get_settings()
    existing = await session.scalar(select(HelpRequestReview.id).where(HelpRequestReview.help_request_id == help_request_id))
    if existing:
        raise ValueError("Отзыв по этой заявке уже оставлен.")
    req = await session.get(HelpRequest, help_request_id)
    if not req or req.beneficiary_id != reviewer_user_id:
        raise ValueError("Нет прав на отзыв.")
    if not req.helper_user_id:
        raise ValueError("У заявки нет назначенного помощника.")
    rev = HelpRequestReview(
        help_request_id=help_request_id,
        reviewer_user_id=reviewer_user_id,
        reviewed_user_id=req.helper_user_id,
        is_positive=is_positive,
        comment=(comment or "").strip() or None,
    )
    session.add(rev)
    await session.flush()
    if is_positive:
        await apply_rating_delta(
            session,
            user_id=req.helper_user_id,
            delta=settings.rating_points_help_review_helper,
            reason="help_review_pos",
            ref_type="help_request",
            ref_id=help_request_id,
        )
        await apply_rating_delta(
            session,
            user_id=reviewer_user_id,
            delta=settings.rating_points_help_review_author,
            reason="help_review_author",
            ref_type="help_request",
            ref_id=help_request_id,
        )
        await maybe_notify_level_up(session, user_id=req.helper_user_id)
        await maybe_notify_level_up(session, user_id=reviewer_user_id)
    return rev


async def submit_shift_review(
    session: AsyncSession,
    *,
    user_id: int,
    slot_id: int,
    stars: int,
    comment: str | None = None,
) -> ShiftReview:
    settings = get_settings()
    if stars < 1 or stars > 5:
        raise ValueError("Оценка от 1 до 5.")
    existing = await session.scalar(select(ShiftReview.id).where(ShiftReview.user_id == user_id, ShiftReview.slot_id == slot_id))
    if existing:
        raise ValueError("Вы уже оставили отзыв об этой смене.")
    row = ShiftReview(user_id=user_id, slot_id=slot_id, stars=stars, comment=(comment or "").strip() or None)
    session.add(row)
    await session.flush()
    if settings.rating_points_shift_survey > 0:
        await apply_rating_delta(
            session,
            user_id=user_id,
            delta=settings.rating_points_shift_survey,
            reason="shift_survey",
            ref_type="slot",
            ref_id=slot_id,
        )
        await maybe_notify_level_up(session, user_id=user_id)
    return row


async def helper_review_stats(session: AsyncSession, *, helper_user_id: int) -> tuple[float, int]:
    stmt = select(HelpRequestReview.is_positive).where(HelpRequestReview.reviewed_user_id == helper_user_id)
    rows = list((await session.execute(stmt)).scalars().all())
    if not rows:
        return 0.0, 0
    pos = sum(1 for x in rows if x)
    return round(100.0 * pos / len(rows), 1), len(rows)
