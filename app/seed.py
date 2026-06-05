"""
Заполнение справочников и демо-события: python -m app.seed
Требуется DATABASE_URL и поднятый PostgreSQL.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import _session_factory
from app.models import (
    Event,
    EventSlot,
    EventStatus,
    EventType,
    Organization,
    Role,
    Skill,
    User,
    UserRole,
)


async def _ensure_org(session: AsyncSession) -> Organization:
    stmt = select(Organization).where(Organization.slug == "demo")
    r = await session.execute(stmt)
    org = r.scalar_one_or_none()
    if org:
        return org
    org = Organization(name="Демо НКО", slug="demo")
    session.add(org)
    await session.flush()
    return org


async def _ensure_event_type(session: AsyncSession) -> EventType:
    stmt = select(EventType).where(EventType.slug == "distribution")
    r = await session.execute(stmt)
    et = r.scalar_one_or_none()
    if et:
        return et
    et = EventType(name="Раздача помощи", slug="distribution")
    session.add(et)
    await session.flush()
    return et


async def _ensure_skills(session: AsyncSession) -> None:
    for name in ("Водитель", "Логистика", "Общение с людьми"):
        stmt = select(Skill).where(Skill.name == name)
        r = await session.execute(stmt)
        if r.scalar_one_or_none() is None:
            session.add(Skill(name=name))
    await session.flush()


async def seed() -> None:
    async with _session_factory()() as session:
        org = await _ensure_org(session)
        et = await _ensure_event_type(session)
        await _ensure_skills(session)

        # Демо-событие создаётся только если нет опубликованных
        stmt = select(Event.id).where(Event.organization_id == org.id).limit(1)
        r = await session.execute(stmt)
        if r.scalar_one_or_none() is None:
            # Первый пользователь-координатор появится из бота; временно coordinator_user_id=1 может сломаться
            # Создаём событие без координатора в БД: требуется существующий user id 1
            u_stmt = select(User.id).order_by(User.id).limit(1)
            ur = await session.execute(u_stmt)
            uid = ur.scalar_one_or_none()
            if uid is None:
                print("Сначала запустите бота и нажмите /start, затем снова python -m app.seed")
                await session.rollback()
                return

            cr_stmt = select(UserRole).where(
                UserRole.user_id == uid,
                UserRole.role == Role.coordinator,
                UserRole.organization_id == org.id,
            )
            if (await session.execute(cr_stmt)).scalar_one_or_none() is None:
                session.add(UserRole(user_id=uid, role=Role.coordinator, organization_id=org.id))

            start = datetime.now(timezone.utc) + timedelta(days=1)
            end = start + timedelta(hours=3)
            ev = Event(
                organization_id=org.id,
                coordinator_user_id=uid,
                event_type_id=et.id,
                title="Демо: раздача продуктовых наборов",
                description="Тестовое событие для дипломного стенда.",
                location_text="ул. Примерная, 1",
                status=EventStatus.published,
            )
            session.add(ev)
            await session.flush()
            slot = EventSlot(
                event_id=ev.id,
                starts_at=start,
                ends_at=end,
                quota=5,
                signup_deadline_at=start - timedelta(hours=1),
            )
            session.add(slot)

        await session.commit()
        print("Seed выполнен.")


def main() -> None:
    asyncio.run(seed())


if __name__ == "__main__":
    main()
