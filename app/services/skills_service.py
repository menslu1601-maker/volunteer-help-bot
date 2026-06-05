from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Skill, SlotSkillRequirement, UserSkill


async def list_all_skills(session: AsyncSession) -> list[Skill]:
    r = await session.execute(select(Skill).order_by(Skill.name))
    return list(r.scalars().all())


async def user_skill_ids(session: AsyncSession, user_id: int) -> set[int]:
    r = await session.execute(select(UserSkill.skill_id).where(UserSkill.user_id == user_id))
    return set(r.scalars().all())


async def toggle_user_skill(session: AsyncSession, *, user_id: int, skill_id: int) -> bool:
    """Возвращает True, если навык теперь включён."""
    exists = await session.scalar(
        select(UserSkill.skill_id).where(UserSkill.user_id == user_id, UserSkill.skill_id == skill_id)
    )
    if exists is not None:
        await session.execute(delete(UserSkill).where(UserSkill.user_id == user_id, UserSkill.skill_id == skill_id))
        return False
    session.add(UserSkill(user_id=user_id, skill_id=skill_id))
    await session.flush()
    return True


async def add_skill_global(session: AsyncSession, *, name: str) -> Skill:
    n = name.strip()[:128]
    if not n:
        raise ValueError("Пустое название.")
    existing = await session.scalar(select(Skill.id).where(Skill.name == n))
    if existing is not None:
        raise ValueError("Навык с таким именем уже есть.")
    row = Skill(name=n)
    session.add(row)
    await session.flush()
    return row


async def rename_skill(session: AsyncSession, skill: Skill, new_name: str) -> None:
    skill.name = new_name.strip()[:128]
    await session.flush()


async def can_delete_skill(session: AsyncSession, skill_id: int) -> bool:
    u = await session.scalar(select(UserSkill.user_id).where(UserSkill.skill_id == skill_id).limit(1))
    if u is not None:
        return False
    s = await session.scalar(select(SlotSkillRequirement.slot_id).where(SlotSkillRequirement.skill_id == skill_id).limit(1))
    return s is None


async def delete_skill_row(session: AsyncSession, skill: Skill) -> None:
    if not await can_delete_skill(session, skill.id):
        raise ValueError("Навык используется в профилях или требованиях смен — удалите привязки сначала.")
    await session.delete(skill)
