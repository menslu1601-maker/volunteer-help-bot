from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from aiogram.types import User as TgUser

from app.models import AccountKind, Role, User, UserRole


async def get_user_by_telegram(session: AsyncSession, telegram_id: int) -> User | None:
    stmt = select(User).where(User.telegram_id == telegram_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def ensure_user(session: AsyncSession, tg_user: TgUser) -> User:
    user = await get_user_by_telegram(session, tg_user.id)
    if user:
        if tg_user.username and user.username != tg_user.username:
            user.username = tg_user.username
        if not user.display_name and (tg_user.full_name or tg_user.first_name):
            user.display_name = tg_user.full_name or tg_user.first_name
        return user
    user = User(
        telegram_id=tg_user.id,
        username=tg_user.username,
        display_name=tg_user.full_name or tg_user.first_name,
    )
    session.add(user)
    await session.flush()
    return user


async def set_account_kind(session: AsyncSession, user: User, kind: AccountKind) -> None:
    user.account_kind = kind
    await _sync_volunteer_role_for_account_kind(session, user)


async def _sync_volunteer_role_for_account_kind(session: AsyncSession, user: User) -> None:
    if user.account_kind == AccountKind.helper:
        stmt = select(UserRole.id).where(
            UserRole.user_id == user.id,
            UserRole.role == Role.volunteer,
            UserRole.organization_id.is_(None),
        )
        r = await session.execute(stmt)
        if r.scalar_one_or_none() is None:
            session.add(UserRole(user_id=user.id, role=Role.volunteer, organization_id=None))
    elif user.account_kind == AccountKind.beneficiary:
        await session.execute(
            delete(UserRole).where(
                UserRole.user_id == user.id,
                UserRole.role == Role.volunteer,
                UserRole.organization_id.is_(None),
            )
        )


async def user_has_role(
    session: AsyncSession,
    user_id: int,
    role: Role,
    *,
    organization_id: int | None = None,
) -> bool:
    stmt = (
        select(UserRole.id)
        .where(UserRole.user_id == user_id, UserRole.role == role)
        .limit(1)
    )
    if organization_id is not None:
        stmt = stmt.where(UserRole.organization_id == organization_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none() is not None


async def load_user_with_roles(session: AsyncSession, user_id: int) -> User | None:
    stmt = select(User).options(selectinload(User.roles)).where(User.id == user_id)
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def is_admin(session: AsyncSession, user_id: int) -> bool:
    return await user_has_role(session, user_id, Role.admin)


async def is_coordinator(session: AsyncSession, user_id: int) -> bool:
    if await is_admin(session, user_id):
        return True
    return await user_has_role(session, user_id, Role.coordinator)
