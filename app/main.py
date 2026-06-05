from __future__ import annotations

import asyncio
import logging
import os
import sys
from urllib.parse import urlparse

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from app.bot.handlers import setup_routers
from app.bot.middlewares.db import DbSessionMiddleware
from app.bot.middlewares.throttling import ThrottlingMiddleware
from app.config import Settings, get_settings
from app.db.session import _session_factory
from app.models import AccountKind, ProfileStatus, Role, User, UserRole
from app.services.bootstrap_catalog import bootstrap_catalog
from app.services.user_service import set_account_kind
from app.workers.notifications import flush_pending_notifications


def _resolve_proxy_url(settings: Settings) -> str | None:
    """Порядок: TELEGRAM_PROXY в .env, затем системные HTTPS_PROXY / HTTP_PROXY."""
    if settings.telegram_proxy:
        return settings.telegram_proxy
    for key in ("HTTPS_PROXY", "HTTP_PROXY", "ALL_PROXY"):
        val = os.environ.get(key)
        if val and val.strip():
            return val.strip()
    return None


def _proxy_log_label(url: str) -> str:
    """Адрес прокси для лога без логина и пароля."""
    parsed = urlparse(url)
    host = parsed.hostname or "?"
    port = parsed.port or (443 if parsed.scheme in ("https", "http") else "")
    port_suffix = f":{port}" if port else ""
    return f"{parsed.scheme}://{host}{port_suffix}"


async def bootstrap_admins() -> None:
    settings = get_settings()
    if not settings.admin_telegram_ids:
        return
    from datetime import datetime, timezone

    async with _session_factory()() as session:
        for tid in settings.admin_telegram_ids:
            stmt = select(User).where(User.telegram_id == tid)
            r = await session.execute(stmt)
            u = r.scalar_one_or_none()
            if not u:
                u = User(
                    telegram_id=tid,
                    display_name="Administrator",
                    profile_status=ProfileStatus.active,
                    consent_at=datetime.now(timezone.utc),
                    notification_settings={},
                    level_notified_up_to=1,
                )
                session.add(u)
                await session.flush()
            stmt = select(UserRole).where(
                UserRole.user_id == u.id,
                UserRole.role == Role.admin,
                UserRole.organization_id.is_(None),
            )
            r2 = await session.execute(stmt)
            if r2.scalar_one_or_none() is None:
                session.add(UserRole(user_id=u.id, role=Role.admin, organization_id=None))
            if u.account_kind is None:
                await set_account_kind(session, u, AccountKind.helper)
            if not u.registration_complete:
                u.registration_complete = True
        await session.commit()


async def setup_bot_commands(bot: Bot) -> None:
    commands = [
        BotCommand(command="start", description="👋 О боте и быстрый старт"),
        BotCommand(command="menu", description="🏠 Главное меню"),
        BotCommand(command="register", description="✏️ Регистрация профиля"),
        BotCommand(command="slots", description="📅 Ближайшие открытые смены"),
        BotCommand(command="openrequests", description="🆘 Открытые заявки о помощи"),
        BotCommand(command="newrequest", description="📝 Новая заявка на помощь"),
        BotCommand(command="myrequests", description="📋 Мои заявки"),
        BotCommand(command="profile", description="👤 Личный кабинет"),
        BotCommand(command="delete_profile", description="🗑 Удалить профиль и данные"),
        BotCommand(command="cancel", description="⛔ Отменить ввод"),
        BotCommand(command="editprofile", description="✏️ Изменить профиль"),
        BotCommand(command="notifications", description="🔔 Настройки уведомлений"),
        BotCommand(command="coord_stats", description="📊 Статистика по событию (админ)"),
        BotCommand(command="coord_events", description="🧭 События и смены (админ)"),
        BotCommand(command="export_stats", description="📊 Экспорт статистики"),
        BotCommand(command="emergency_request", description="⚠️ Экстренная заявка (админ)"),
    ]
    await bot.set_my_commands(commands)


async def main() -> None:
    logging.basicConfig(
        level=getattr(logging, get_settings().log_level.upper(), logging.INFO),
        stream=sys.stdout,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = get_settings()
    if not settings.bot_token:
        raise SystemExit("Укажите BOT_TOKEN в .env")

    await bootstrap_admins()
    await bootstrap_catalog()

    bot: Bot | None = None
    scheduler: AsyncIOScheduler | None = None
    try:
        proxy_url = _resolve_proxy_url(settings)
        if proxy_url:
            logging.getLogger(__name__).info(
                "Прокси для Telegram API: %s (TELEGRAM_PROXY / HTTPS_PROXY)",
                _proxy_log_label(proxy_url),
            )
            session = AiohttpSession(proxy=proxy_url, timeout=settings.telegram_request_timeout)
            bot = Bot(
                token=settings.bot_token,
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
                session=session,
            )
        else:
            bot = Bot(
                token=settings.bot_token,
                default=DefaultBotProperties(parse_mode=ParseMode.HTML),
            )
        await setup_bot_commands(bot)

        dp = Dispatcher(storage=MemoryStorage())
        dp.update.middleware(ThrottlingMiddleware(rate_limit_sec=0.45))
        dp.update.middleware(DbSessionMiddleware())
        dp.include_router(setup_routers())

        scheduler = AsyncIOScheduler()
        scheduler.add_job(
            flush_pending_notifications,
            "interval",
            seconds=45,
            kwargs={"bot": bot},
            id="notifications",
            replace_existing=True,
        )
        scheduler.start()
        await dp.start_polling(bot)
    except Exception as exc:
        log = logging.getLogger(__name__)
        proxy_url = _resolve_proxy_url(settings)
        if proxy_url:
            log.error(
                "Не удалось подключиться к Telegram через прокси %s. "
                "Проверьте, что VPN/прокси запущен и порт в TELEGRAM_PROXY верный "
                "(часто http://127.0.0.1:7890).",
                _proxy_log_label(proxy_url),
            )
        elif "api.telegram.org" in str(exc).lower() or "TelegramNetworkError" in type(exc).__name__:
            log.error(
                "Нет доступа к api.telegram.org. "
                "Укажите в .env TELEGRAM_PROXY=http://127.0.0.1:7890 (или порт вашего VPN)."
            )
        raise
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)
        if bot is not None:
            await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
