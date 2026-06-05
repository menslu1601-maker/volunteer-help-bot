import logging
from datetime import datetime, timezone

from aiogram import Bot
from aiogram.exceptions import TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import _session_factory
from app.models import NotificationJob, NotificationStatus

logger = logging.getLogger(__name__)


def _reply_markup_from_payload(raw: object) -> InlineKeyboardMarkup | None:
    if not raw or not isinstance(raw, list):
        return None
    rows = []
    for row in raw:
        if not isinstance(row, list):
            continue
        buttons = []
        for b in row:
            if isinstance(b, dict) and "text" in b and "callback_data" in b:
                buttons.append(
                    InlineKeyboardButton(text=str(b["text"])[:64], callback_data=str(b["callback_data"])[:64])
                )
        if buttons:
            rows.append(buttons)
    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


async def _process_batch(session: AsyncSession, bot: Bot) -> int:
    now = datetime.now(timezone.utc)
    stmt = (
        select(NotificationJob)
        .where(
            NotificationJob.status == NotificationStatus.pending,
            NotificationJob.scheduled_at <= now,
        )
        .limit(30)
        .with_for_update(skip_locked=True)
    )
    result = await session.execute(stmt)
    jobs = list(result.scalars().all())
    sent = 0
    for job in jobs:
        text = job.payload.get("text") or str(job.payload)
        markup = _reply_markup_from_payload(job.payload.get("reply_markup"))
        parse_mode = job.payload.get("parse_mode")
        kwargs: dict = {"chat_id": job.chat_id, "text": text}
        if markup:
            kwargs["reply_markup"] = markup
        if parse_mode in ("HTML", "Markdown", "MarkdownV2"):
            kwargs["parse_mode"] = parse_mode
        try:
            await bot.send_message(**kwargs)
        except TelegramForbiddenError:
            job.status = NotificationStatus.skipped
            logger.warning("User blocked bot, skip notification user_id=%s", job.user_id)
        except Exception:
            logger.exception("Failed to send notification id=%s", job.id)
            job.status = NotificationStatus.failed
        else:
            job.status = NotificationStatus.sent
            job.sent_at = now
            sent += 1
    return sent


async def flush_pending_notifications(bot: Bot) -> None:
    async with _session_factory()() as session:
        try:
            await _process_batch(session, bot)
            await session.commit()
        except Exception:
            await session.rollback()
            raise
