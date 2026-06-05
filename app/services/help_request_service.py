from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import HelpRequest, HelpRequestStatus


class HelpRequestError(Exception):
    pass


async def create_help_request(
    session: AsyncSession,
    *,
    beneficiary_id: int,
    title: str,
    description: str | None,
) -> HelpRequest:
    row = HelpRequest(
        beneficiary_id=beneficiary_id,
        title=title.strip()[:255],
        description=(description or "").strip() or None,
        status=HelpRequestStatus.open,
    )
    session.add(row)
    await session.flush()
    return row


async def list_open_requests(session: AsyncSession, *, limit: int = 15) -> list[HelpRequest]:
    stmt = (
        select(HelpRequest)
        .where(HelpRequest.status == HelpRequestStatus.open)
        .order_by(HelpRequest.created_at.desc())
        .limit(limit)
    )
    r = await session.execute(stmt)
    return list(r.scalars().all())


async def list_beneficiary_requests(session: AsyncSession, *, user_id: int, limit: int = 20) -> list[HelpRequest]:
    stmt = (
        select(HelpRequest)
        .where(HelpRequest.beneficiary_id == user_id)
        .order_by(HelpRequest.id.desc())
        .limit(limit)
    )
    r = await session.execute(stmt)
    return list(r.scalars().all())


async def get_request(session: AsyncSession, request_id: int) -> HelpRequest | None:
    return await session.get(HelpRequest, request_id)


async def take_request(session: AsyncSession, *, request_id: int, helper_user_id: int) -> HelpRequest:
    stmt = select(HelpRequest).where(HelpRequest.id == request_id).with_for_update()
    r = await session.execute(stmt)
    req = r.scalar_one_or_none()
    if not req:
        raise HelpRequestError("Заявка не найдена.")
    if req.status != HelpRequestStatus.open:
        raise HelpRequestError("Заявка уже недоступна.")
    req.status = HelpRequestStatus.taken
    req.helper_user_id = helper_user_id
    await session.flush()
    return req


async def fulfill_request(session: AsyncSession, *, request_id: int, actor_user_id: int) -> HelpRequest:
    stmt = select(HelpRequest).where(HelpRequest.id == request_id).with_for_update()
    r = await session.execute(stmt)
    req = r.scalar_one_or_none()
    if not req:
        raise HelpRequestError("Заявка не найдена.")
    if req.helper_user_id != actor_user_id and req.beneficiary_id != actor_user_id:
        raise HelpRequestError("Нет прав на изменение заявки.")
    if req.status == HelpRequestStatus.open and actor_user_id != req.beneficiary_id:
        raise HelpRequestError("Пока заявка открыта, отметить выполнение может только автор.")
    if req.status in (HelpRequestStatus.fulfilled, HelpRequestStatus.cancelled):
        raise HelpRequestError("Заявка уже закрыта.")
    req.status = HelpRequestStatus.fulfilled
    await session.flush()
    if req.helper_user_id:
        from app.config import get_settings
        from app.services.review_service import schedule_beneficiary_review_prompt
        from app.services.rating_service import apply_rating_delta, maybe_notify_level_up

        settings = get_settings()
        try:
            await apply_rating_delta(
                session,
                user_id=req.helper_user_id,
                delta=settings.rating_points_help_request,
                reason="help_request",
                ref_type="help_request",
                ref_id=req.id,
            )
            await maybe_notify_level_up(session, user_id=req.helper_user_id)
        except Exception:
            pass
        try:
            await schedule_beneficiary_review_prompt(session, req)
        except Exception:
            pass
    return req


async def cancel_request_by_beneficiary(
    session: AsyncSession, *, request_id: int, beneficiary_id: int
) -> HelpRequest:
    stmt = select(HelpRequest).where(HelpRequest.id == request_id).with_for_update()
    r = await session.execute(stmt)
    req = r.scalar_one_or_none()
    if not req:
        raise HelpRequestError("Заявка не найдена.")
    if req.beneficiary_id != beneficiary_id:
        raise HelpRequestError("Это не ваша заявка.")
    if req.status in (HelpRequestStatus.fulfilled, HelpRequestStatus.cancelled):
        raise HelpRequestError("Заявка уже закрыта.")
    req.status = HelpRequestStatus.cancelled
    req.helper_user_id = None
    await session.flush()
    return req
