from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.models import (
    AccountKind,
    EventSlot,
    NotificationKind,
    ProfileStatus,
    Registration,
    RegistrationStatus,
    User,
)
from app.services.notification_service import enqueue_notification
from app.services.rating_service import apply_rating_delta


class RegistrationError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def _locked_slot(session: AsyncSession, slot_id: int) -> EventSlot:
    stmt = (
        select(EventSlot)
        .options(selectinload(EventSlot.event))
        .where(EventSlot.id == slot_id)
        .with_for_update()
    )
    result = await session.execute(stmt)
    slot = result.scalar_one_or_none()
    if not slot:
        raise RegistrationError("Слот не найден.")
    return slot


async def _count_confirmed(session: AsyncSession, slot_id: int) -> int:
    stmt = select(func.count()).select_from(Registration).where(
        Registration.slot_id == slot_id,
        Registration.status == RegistrationStatus.confirmed,
    )
    result = await session.execute(stmt)
    return int(result.scalar_one())


async def _next_waitlist_rank(session: AsyncSession, slot_id: int) -> int:
    stmt = select(func.coalesce(func.max(Registration.waitlist_rank), 0)).where(
        Registration.slot_id == slot_id,
        Registration.status == RegistrationStatus.waitlist,
    )
    result = await session.execute(stmt)
    return int(result.scalar_one()) + 1


async def register_for_slot(session: AsyncSession, *, user: User, slot_id: int) -> Registration:
    if user.profile_status != ProfileStatus.active:
        raise RegistrationError("Завершите профиль и подтвердите согласие (/start).")
    if user.account_kind != AccountKind.helper:
        raise RegistrationError("Запись на смены доступна только помощникам (волонтёрам).")
    if not user.registration_complete:
        raise RegistrationError("Сначала завершите регистрацию (кнопка «✏️ Регистрация»).")

    slot = await _locked_slot(session, slot_id)
    now = _now()
    if slot.signup_deadline_at and now > slot.signup_deadline_at:
        raise RegistrationError("Запись на эту смену закрыта.")

    stmt = select(Registration).where(
        Registration.slot_id == slot_id,
        Registration.user_id == user.id,
    )
    result = await session.execute(stmt)
    existing = result.scalar_one_or_none()

    if existing and existing.status == RegistrationStatus.confirmed:
        raise RegistrationError("Вы уже записаны на эту смену.")
    if existing and existing.status == RegistrationStatus.waitlist:
        reg = existing
        reg.status = RegistrationStatus.confirmed
        reg.waitlist_rank = None
        reg.waitlist_offer_deadline = None
        await session.flush()
        return reg

    if existing and existing.status == RegistrationStatus.cancelled:
        reg = existing
        reg.cancelled_at = None
        reg.is_late_cancel = False
    else:
        reg = Registration(
            slot_id=slot_id,
            user_id=user.id,
            status=RegistrationStatus.confirmed,
        )
        session.add(reg)

    reg.status = RegistrationStatus.confirmed
    reg.waitlist_rank = None
    reg.waitlist_offer_deadline = None
    await session.flush()
    return reg


async def _first_waitlist(session: AsyncSession, slot_id: int) -> Registration | None:
    stmt = (
        select(Registration)
        .where(
            Registration.slot_id == slot_id,
            Registration.status == RegistrationStatus.waitlist,
        )
        .order_by(Registration.waitlist_rank.asc(), Registration.registered_at.asc())
        .limit(1)
        .with_for_update()
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def _promote_waitlist(
    session: AsyncSession,
    *,
    slot: EventSlot,
    promoted: Registration,
) -> None:
    settings = get_settings()
    promoted.status = RegistrationStatus.confirmed
    promoted.waitlist_rank = None
    promoted.waitlist_offer_deadline = None
    await session.flush()
    await enqueue_notification(
        session,
        user_id=promoted.user_id,
        chat_id=(await session.get(User, promoted.user_id)).telegram_id,
        kind=NotificationKind.waitlist_offer,
        payload={
            "text": (
                f"Освободилось место на смену #{slot.id} события «{slot.event.title}». "
                f"Вы переведены из листа ожидания в подтверждённые."
            ),
            "slot_id": slot.id,
        },
        scheduled_at=_now(),
    )


async def cancel_registration(session: AsyncSession, *, user: User, slot_id: int) -> None:
    slot = await _locked_slot(session, slot_id)
    stmt = select(Registration).where(
        Registration.slot_id == slot_id,
        Registration.user_id == user.id,
    )
    result = await session.execute(stmt)
    reg = result.scalar_one_or_none()
    if not reg or reg.status not in (
        RegistrationStatus.confirmed,
        RegistrationStatus.waitlist,
    ):
        raise RegistrationError("Активной записи на эту смену нет.")

    settings = get_settings()
    now = _now()
    free_before = slot.starts_at - timedelta(hours=settings.cancel_free_hours_before_start)
    is_late = now > free_before and reg.status == RegistrationStatus.confirmed

    was_confirmed = reg.status == RegistrationStatus.confirmed
    reg.status = RegistrationStatus.cancelled
    reg.cancelled_at = now
    reg.is_late_cancel = is_late
    reg.waitlist_rank = None
    reg.waitlist_offer_deadline = None
    await session.flush()

    if is_late:
        await apply_rating_delta(
            session,
            user_id=user.id,
            delta=-2,
            reason="late_cancel",
            ref_type="slot",
            ref_id=slot_id,
        )

    if was_confirmed:
        nxt = await _first_waitlist(session, slot_id)
        if nxt:
            await _promote_waitlist(session, slot=slot, promoted=nxt)


class CoordinatorRegistrationError(Exception):
    pass


async def coordinator_cancel_registration(
    session: AsyncSession,
    *,
    coordinator_user_id: int,
    registration_id: int,
) -> None:
    reg = await session.get(Registration, registration_id)
    if not reg:
        raise CoordinatorRegistrationError("Запись не найдена.")
    slot = await _locked_slot(session, reg.slot_id)
    ev = slot.event
    if ev.coordinator_user_id != coordinator_user_id:
        raise CoordinatorRegistrationError("Нет доступа к этой смене.")
    if reg.status not in (RegistrationStatus.confirmed, RegistrationStatus.waitlist):
        raise CoordinatorRegistrationError("Запись уже неактивна.")

    was_confirmed = reg.status == RegistrationStatus.confirmed
    reg.status = RegistrationStatus.cancelled
    reg.cancelled_at = _now()
    reg.is_late_cancel = False
    reg.waitlist_rank = None
    reg.waitlist_offer_deadline = None
    await session.flush()

    if was_confirmed:
        nxt = await _first_waitlist(session, reg.slot_id)
        if nxt:
            await _promote_waitlist(session, slot=slot, promoted=nxt)


async def coordinator_confirm_waitlist_entry(
    session: AsyncSession,
    *,
    coordinator_user_id: int,
    registration_id: int,
) -> None:
    reg = await session.get(Registration, registration_id)
    if not reg:
        raise CoordinatorRegistrationError("Запись не найдена.")
    slot = await _locked_slot(session, reg.slot_id)
    ev = slot.event
    if ev.coordinator_user_id != coordinator_user_id:
        raise CoordinatorRegistrationError("Нет доступа к этой смене.")
    if reg.status != RegistrationStatus.waitlist:
        raise CoordinatorRegistrationError("Это не запись из листа ожидания.")

    confirmed = await _count_confirmed(session, reg.slot_id)
    if confirmed >= slot.quota:
        raise CoordinatorRegistrationError("Квота заполнена, сначала освободите место.")

    await _promote_waitlist(session, slot=slot, promoted=reg)
