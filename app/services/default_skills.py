"""Навыки по умолчанию при пустом справочнике."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.skills_service import add_skill_global, list_all_skills

DEFAULT_SKILL_NAMES: tuple[str, ...] = (
    "🩺 Медик",
    "🚗 Водитель",
    "📦 Грузчик",
    "💻 IT-помощь",
    "🛒 Закуп продуктов",
    "💬 Психолог",
    "🔧 Ремонт",
    "📄 Документы",
)


async def ensure_default_skills(session: AsyncSession) -> int:
    """Создаёт навыки по умолчанию, если справочник пуст. Возвращает число созданных."""
    if await list_all_skills(session):
        return 0
    created = 0
    for name in DEFAULT_SKILL_NAMES:
        try:
            await add_skill_global(session, name=name)
            created += 1
        except ValueError:
            pass
    return created
