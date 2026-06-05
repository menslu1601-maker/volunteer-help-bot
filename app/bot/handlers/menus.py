from aiogram import F, Router
from aiogram.enums import ParseMode
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.handlers.common import send_main_dashboard
from app.bot.menu_buttons import MenuButton
from app.models import ProfileStatus
from app.services.user_service import ensure_user, is_admin

router = Router(name="menus")


@router.message(F.text == MenuButton.HOME, StateFilter(None))
@router.message(Command("menu"), StateFilter(None))
async def go_home(message: Message, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    user = await ensure_user(session, message.from_user)
    if (
        user.account_kind
        and user.consent_at
        and user.profile_status == ProfileStatus.active
        and user.registration_complete
    ):
        await send_main_dashboard(message, session, user)
        return
    await message.answer("Нажмите /start, чтобы продолжить настройку профиля.")


@router.message(F.text == MenuButton.HELPER_SLOTS, StateFilter(None))
async def menu_slots(message: Message, session: AsyncSession) -> None:
    user = await ensure_user(session, message.from_user)
    if await is_admin(session, user.id):
        await message.answer(
            "Кнопка «📅 Смены» — для волонтёров (запись на смены).\n\n"
            "Чтобы <b>добавить</b> смену к событию: /coord_events → выберите событие → "
            "«➕ Добавить смену».",
            parse_mode="HTML",
        )
        return
    from app.bot.handlers.volunteer import show_slots_messages

    await show_slots_messages(message, session)
