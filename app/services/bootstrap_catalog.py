"""Справочники при старте бота (организация, типы событий)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import _session_factory
from app.models import EventType, Organization

DEFAULT_EVENT_TYPES: tuple[tuple[str, str], ...] = (
    ("Раздача помощи", "distribution"),
    ("Волонтёрская смена", "volunteer_shift"),
    ("Доставка / логистика", "logistics"),
    ("Другое", "other"),
)


async def ensure_default_organization(session: AsyncSession) -> Organization:
    stmt = select(Organization).where(Organization.slug == "chelyabinsk")
    r = await session.execute(stmt)
    org = r.scalar_one_or_none()
    if org:
        return org
    org = Organization(name="Волонтёрский сервис (Челябинск)", slug="chelyabinsk")
    session.add(org)
    await session.flush()
    return org


async def ensure_default_event_types(session: AsyncSession) -> int:
    created = 0
    for name, slug in DEFAULT_EVENT_TYPES:
        stmt = select(EventType.id).where(EventType.slug == slug)
        if (await session.execute(stmt)).scalar_one_or_none() is not None:
            continue
        session.add(EventType(name=name, slug=slug))
        created += 1
    if created:
        await session.flush()
    return created


async def bootstrap_catalog() -> None:
    async with _session_factory()() as session:
        await ensure_default_organization(session)
        created = await ensure_default_event_types(session)
        if created:
            await session.commit()
