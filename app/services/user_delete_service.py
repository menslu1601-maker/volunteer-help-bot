"""Полное удаление аккаунта пользователя и связанных данных."""

from __future__ import annotations

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AuditLog,
    Broadcast,
    CheckIn,
    Event,
    HelpRequest,
    HelpRequestReview,
    HelpRequestStatus,
    NotificationJob,
    RatingLedger,
    Registration,
    RegistrationStatus,
    ShiftReview,
    SlotReport,
    User,
    UserEventSubscription,
    UserRole,
    UserSkill,
)


class DeleteUserError(Exception):
    """Нельзя удалить пользователя (например, администратор события)."""


async def count_active_registrations(session: AsyncSession, user_id: int) -> int:
    stmt = select(func.count()).select_from(Registration).where(
        Registration.user_id == user_id,
        Registration.status.in_(
            (RegistrationStatus.confirmed, RegistrationStatus.waitlist)
        ),
    )
    return int((await session.execute(stmt)).scalar_one())


async def count_beneficiary_openish_requests(session: AsyncSession, user_id: int) -> int:
    stmt = select(func.count()).select_from(HelpRequest).where(
        HelpRequest.beneficiary_id == user_id,
        HelpRequest.status.in_((HelpRequestStatus.open, HelpRequestStatus.taken)),
    )
    return int((await session.execute(stmt)).scalar_one())


async def count_helper_assigned_requests(session: AsyncSession, user_id: int) -> int:
    stmt = select(func.count()).select_from(HelpRequest).where(
        HelpRequest.helper_user_id == user_id,
    )
    return int((await session.execute(stmt)).scalar_one())


async def delete_all_user_data(session: AsyncSession, *, user_id: int) -> None:
    """Удаляет пользователя и связанные записи. Не удаляет события и смены."""

    stmt_ev = select(Event.id).where(Event.coordinator_user_id == user_id).limit(1)
    if (await session.execute(stmt_ev)).scalar_one_or_none() is not None:
        raise DeleteUserError(
            "Вы указаны ответственным за событие в системе. Удаление профиля недоступно — "
            "обратитесь к администратору сервиса."
        )

    await session.execute(delete(Broadcast).where(Broadcast.created_by_user_id == user_id))
    await session.execute(delete(AuditLog).where(AuditLog.actor_user_id == user_id))
    await session.execute(delete(SlotReport).where(SlotReport.coordinator_user_id == user_id))

    await session.execute(
        update(HelpRequest)
        .where(HelpRequest.helper_user_id == user_id)
        .values(helper_user_id=None, status=HelpRequestStatus.open)
    )

    await session.execute(
        delete(HelpRequestReview).where(
            or_(
                HelpRequestReview.reviewer_user_id == user_id,
                HelpRequestReview.reviewed_user_id == user_id,
            )
        )
    )
    await session.execute(delete(HelpRequest).where(HelpRequest.beneficiary_id == user_id))
    await session.execute(delete(ShiftReview).where(ShiftReview.user_id == user_id))
    await session.execute(delete(CheckIn).where(CheckIn.user_id == user_id))
    await session.execute(delete(Registration).where(Registration.user_id == user_id))
    await session.execute(delete(RatingLedger).where(RatingLedger.user_id == user_id))
    await session.execute(
        delete(UserEventSubscription).where(UserEventSubscription.user_id == user_id)
    )
    await session.execute(delete(UserSkill).where(UserSkill.user_id == user_id))
    await session.execute(delete(UserRole).where(UserRole.user_id == user_id))
    await session.execute(delete(NotificationJob).where(NotificationJob.user_id == user_id))

    await session.execute(delete(User).where(User.id == user_id))
    await session.flush()
    session.expunge_all()
    await session.commit()
