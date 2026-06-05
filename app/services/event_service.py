from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import (
    CheckIn,
    Event,
    EventSlot,
    EventStatus,
    EventType,
    Organization,
    Registration,
    RegistrationStatus,
    Role,
    SlotSkillRequirement,
    UserRole,
    UserSkill,
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


# Квота в БД сохраняется для совместимости; лимит мест в UI не используется.
UNLIMITED_SLOT_QUOTA = 9999


def skill_match_clause_for_helper(user_id: int):
    return ~exists(
        select(1).where(
            SlotSkillRequirement.slot_id == EventSlot.id,
            SlotSkillRequirement.skill_id.not_in(
                select(UserSkill.skill_id).where(UserSkill.user_id == user_id)
            ),
        )
    )


async def user_matches_slot_skills(session: AsyncSession, user_id: int, slot_id: int) -> bool:
    missing = await session.scalar(
        select(
            exists(
                select(1).where(
                    SlotSkillRequirement.slot_id == slot_id,
                    SlotSkillRequirement.skill_id.not_in(
                        select(UserSkill.skill_id).where(UserSkill.user_id == user_id)
                    ),
                )
            )
        )
    )
    return not bool(missing)


async def list_upcoming_slots(
    session: AsyncSession,
    *,
    helper_user_id: int | None = None,
    limit: int = 8,
) -> list[EventSlot]:
    stmt = (
        select(EventSlot)
        .join(Event, Event.id == EventSlot.event_id)
        .options(selectinload(EventSlot.event), selectinload(EventSlot.requirements))
        .where(
            Event.status == EventStatus.published,
            Event.archived.is_(False),
            EventSlot.starts_at > _now(),
        )
    )
    if helper_user_id is not None:
        stmt = stmt.where(skill_match_clause_for_helper(helper_user_id))
    stmt = stmt.order_by(EventSlot.starts_at).limit(limit)
    result = await session.execute(stmt)
    return list(result.scalars().unique().all())


async def resolve_organization_id_for_coordinator(session: AsyncSession, user_id: int) -> int | None:
    stmt = (
        select(UserRole.organization_id)
        .where(
            UserRole.user_id == user_id,
            UserRole.role == Role.coordinator,
            UserRole.organization_id.isnot(None),
        )
        .limit(1)
    )
    oid = await session.scalar(stmt)
    if oid:
        return oid
    return await session.scalar(select(Organization.id).order_by(Organization.id).limit(1))


async def list_event_types(session: AsyncSession) -> list[EventType]:
    r = await session.execute(select(EventType).order_by(EventType.name))
    return list(r.scalars().all())


async def admin_list_events(session: AsyncSession, *, limit: int = 30) -> list[Event]:
    stmt = (
        select(Event)
        .options(selectinload(Event.slots))
        .order_by(Event.id.desc())
        .limit(limit)
    )
    r = await session.execute(stmt)
    return list(r.scalars().unique().all())


async def load_event_for_admin(session: AsyncSession, *, event_id: int) -> Event | None:
    stmt = (
        select(Event)
        .options(selectinload(Event.slots))
        .where(Event.id == event_id)
    )
    r = await session.execute(stmt)
    return r.scalar_one_or_none()


async def coordinator_list_events(session: AsyncSession, *, coordinator_user_id: int) -> list[Event]:
    stmt = (
        select(Event)
        .options(selectinload(Event.slots))
        .where(Event.coordinator_user_id == coordinator_user_id)
        .order_by(Event.id.desc())
        .limit(30)
    )
    r = await session.execute(stmt)
    return list(r.scalars().unique().all())


async def load_event_for_coordinator(
    session: AsyncSession, *, event_id: int, coordinator_user_id: int
) -> Event | None:
    stmt = (
        select(Event)
        .options(selectinload(Event.slots))
        .where(Event.id == event_id, Event.coordinator_user_id == coordinator_user_id)
    )
    r = await session.execute(stmt)
    return r.scalar_one_or_none()


async def load_slot_for_coordinator(
    session: AsyncSession, *, slot_id: int, coordinator_user_id: int
) -> EventSlot | None:
    stmt = (
        select(EventSlot)
        .options(selectinload(EventSlot.event), selectinload(EventSlot.requirements))
        .join(Event, Event.id == EventSlot.event_id)
        .where(EventSlot.id == slot_id, Event.coordinator_user_id == coordinator_user_id)
    )
    r = await session.execute(stmt)
    return r.scalar_one_or_none()


async def load_slot_for_admin(session: AsyncSession, *, slot_id: int) -> EventSlot | None:
    """Любая смена по ID — для администратора."""
    stmt = (
        select(EventSlot)
        .options(selectinload(EventSlot.event), selectinload(EventSlot.requirements))
        .where(EventSlot.id == slot_id)
    )
    r = await session.execute(stmt)
    return r.scalar_one_or_none()


async def list_slots_for_admin(session: AsyncSession, *, limit: int = 15) -> list[EventSlot]:
    stmt = (
        select(EventSlot)
        .options(selectinload(EventSlot.event))
        .join(Event, Event.id == EventSlot.event_id)
        .order_by(EventSlot.starts_at.desc())
        .limit(limit)
    )
    r = await session.execute(stmt)
    return list(r.scalars().unique().all())


async def create_event(
    session: AsyncSession,
    *,
    coordinator_user_id: int,
    organization_id: int,
    title: str,
    description: str | None,
    event_type_id: int | None,
    status: EventStatus = EventStatus.published,
) -> Event:
    ev = Event(
        organization_id=organization_id,
        coordinator_user_id=coordinator_user_id,
        event_type_id=event_type_id,
        title=title.strip()[:255],
        description=(description or "").strip() or None,
        status=status,
        archived=False,
    )
    session.add(ev)
    await session.flush()
    return ev


async def set_event_archived(session: AsyncSession, event: Event, *, archived: bool) -> None:
    event.archived = archived


async def update_event_fields(session: AsyncSession, event: Event, **fields: Any) -> None:
    allowed = {"title", "description", "location_text", "status", "event_type_id"}
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k == "title" and v is not None:
            setattr(event, k, str(v).strip()[:255])
        elif k == "description" and v is not None:
            setattr(event, k, str(v).strip() or None)
        elif k == "location_text" and v is not None:
            setattr(event, k, str(v).strip()[:512] or None)
        elif k == "status" and v is not None:
            setattr(event, k, v)
        elif k == "event_type_id":
            setattr(event, k, v)


async def create_slot(
    session: AsyncSession,
    *,
    event_id: int,
    starts_at: datetime,
    ends_at: datetime,
    quota: int = UNLIMITED_SLOT_QUOTA,
    signup_deadline_at: datetime | None = None,
    checkin_opens_at: datetime | None,
    checkin_closes_at: datetime | None,
    skill_ids: list[int] | None = None,
) -> EventSlot:
    slot = EventSlot(
        event_id=event_id,
        starts_at=starts_at,
        ends_at=ends_at,
        quota=UNLIMITED_SLOT_QUOTA,
        signup_deadline_at=signup_deadline_at or starts_at,
        checkin_opens_at=checkin_opens_at,
        checkin_closes_at=checkin_closes_at,
    )
    session.add(slot)
    await session.flush()
    if skill_ids:
        for sid in skill_ids:
            session.add(SlotSkillRequirement(slot_id=slot.id, skill_id=sid))
    await session.flush()
    return slot


async def replace_slot_skill_requirements(session: AsyncSession, slot_id: int, skill_ids: list[int]) -> None:
    await session.execute(delete(SlotSkillRequirement).where(SlotSkillRequirement.slot_id == slot_id))
    await session.flush()
    for sid in skill_ids:
        session.add(SlotSkillRequirement(slot_id=slot_id, skill_id=sid))
    await session.flush()


async def count_active_registrations(session: AsyncSession, slot_id: int) -> int:
    stmt = select(func.count()).select_from(Registration).where(
        Registration.slot_id == slot_id,
        Registration.status.in_((RegistrationStatus.confirmed, RegistrationStatus.waitlist)),
    )
    return int((await session.execute(stmt)).scalar_one())


async def count_confirmed_registrations(session: AsyncSession, slot_id: int) -> int:
    stmt = select(func.count()).select_from(Registration).where(
        Registration.slot_id == slot_id,
        Registration.status == RegistrationStatus.confirmed,
    )
    return int((await session.execute(stmt)).scalar_one())


async def update_slot_times(
    session: AsyncSession,
    slot: EventSlot,
    *,
    starts_at: datetime | None = None,
    ends_at: datetime | None = None,
    quota: int | None = None,
    signup_deadline_at: datetime | None = None,
    checkin_opens_at: datetime | None = None,
    checkin_closes_at: datetime | None = None,
) -> None:
    n = await count_active_registrations(session, slot.id)
    if n > 0:
        if starts_at is not None and starts_at != slot.starts_at:
            raise ValueError("Нельзя менять время начала: на смену уже есть записи.")
        if ends_at is not None and ends_at != slot.ends_at:
            raise ValueError("Нельзя менять время окончания: на смену уже есть записи.")
    if starts_at is not None:
        slot.starts_at = starts_at
    if ends_at is not None:
        slot.ends_at = ends_at
    if quota is not None:
        slot.quota = max(1, quota)
    if signup_deadline_at is not None:
        slot.signup_deadline_at = signup_deadline_at
    if checkin_opens_at is not None:
        slot.checkin_opens_at = checkin_opens_at
    if checkin_closes_at is not None:
        slot.checkin_closes_at = checkin_closes_at


async def delete_slot_if_allowed(session: AsyncSession, slot: EventSlot) -> None:
    if await count_confirmed_registrations(session, slot.id) > 0:
        raise ValueError("Нельзя удалить смену: есть подтверждённые записи.")
    n_wait = await session.scalar(
        select(func.count()).select_from(Registration).where(
            Registration.slot_id == slot.id,
            Registration.status == RegistrationStatus.waitlist,
        )
    )
    if n_wait and int(n_wait) > 0:
        raise ValueError("Нельзя удалить смену: есть лист ожидания. Отмените записи или переведите вручную.")
    await session.delete(slot)


async def event_statistics(session: AsyncSession, *, event_id: int) -> dict[str, Any]:
    stmt = select(EventSlot.id).where(EventSlot.event_id == event_id)
    slot_ids = list((await session.execute(stmt)).scalars().all())
    confirmed = 0
    checkins = 0
    if slot_ids:
        confirmed = int(
            (
                await session.execute(
                    select(func.count()).select_from(Registration).where(
                        Registration.slot_id.in_(slot_ids),
                        Registration.status == RegistrationStatus.confirmed,
                    )
                )
            ).scalar_one()
        )
        checkins = int(
            (
                await session.execute(
                    select(func.count()).select_from(CheckIn).where(CheckIn.slot_id.in_(slot_ids))
                )
            ).scalar_one()
        )
    return {
        "slots_count": len(slot_ids),
        "confirmed": confirmed,
        "checkins": checkins,
    }


async def event_volunteers_report_rows(session: AsyncSession, *, event_id: int) -> list[dict[str, Any]]:
    from app.models import User

    r2 = await session.execute(
        select(Registration, User)
        .join(User, User.id == Registration.user_id)
        .join(EventSlot, EventSlot.id == Registration.slot_id)
        .where(EventSlot.event_id == event_id, Registration.status != RegistrationStatus.cancelled)
        .order_by(Registration.slot_id, Registration.id)
    )
    out: list[dict[str, Any]] = []
    for reg, u in r2.all():
        has_ci = await session.scalar(
            select(CheckIn.id).where(CheckIn.slot_id == reg.slot_id, CheckIn.user_id == reg.user_id).limit(1)
        )
        out.append(
            {
                "slot_id": reg.slot_id,
                "display_name": u.display_name or "",
                "telegram_id": u.telegram_id,
                "status": reg.status.value,
                "checked_in": bool(has_ci),
            }
        )
    return out
