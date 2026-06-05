from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.chelyabinsk import (
    CHELYABINSK_CITY,
    CHELYABINSK_DISTRICTS,
    district_inline_keyboard,
    format_district,
)
from app.bot.keyboards.reply_menus import main_menu_keyboard, phone_or_skip_keyboard
from app.bot.states import ProfileEditStates
from app.services.user_prefs import DEFAULT_NOTIFICATION_SETTINGS, merged_notification_settings
from app.services.user_service import ensure_user
from app.services.validation import validate_display_name

router = Router(name="profile_editor")


def _nf_kb(settings: dict) -> InlineKeyboardMarkup:
    def on(key: str) -> str:
        return "✅" if settings.get(key, True) else "❌"

    qh = settings.get("quiet_hours") or {}
    qon = "✅" if qh.get("enabled") else "❌"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"{on('new_help_requests')} Заявки о помощи", callback_data="nf:t:new_help_requests")],
            [InlineKeyboardButton(text=f"{on('new_shifts')} Новые смены", callback_data="nf:t:new_shifts")],
            [InlineKeyboardButton(text=f"{on('shift_reminders')} Напоминания о сменах", callback_data="nf:t:shift_reminders")],
            [InlineKeyboardButton(text=f"{qon} Тихий час 22–09", callback_data="nf:q:toggle")],
        ]
    )


@router.message(Command("editprofile"))
async def cmd_editprofile(message: Message, session: AsyncSession) -> None:
    user = await ensure_user(session, message.from_user)
    if not user.registration_complete:
        await message.answer("Сначала завершите базовую регистрацию.")
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✏️ Имя", callback_data="pf:n")],
            [InlineKeyboardButton(text="📞 Телефон", callback_data="pf:p")],
            [InlineKeyboardButton(text="🏠 Район (Челябинск)", callback_data="pf:d")],
            [InlineKeyboardButton(text="🔔 Уведомления", callback_data="pf:nf")],
        ]
    )
    await message.answer("Что изменить?", reply_markup=kb)


@router.callback_query(F.data == "pf:n")
async def cb_pf_name(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(ProfileEditStates.name)
    await callback.answer()
    if callback.message:
        await callback.message.answer("Новое имя (буквы, минимум 2 символа) или /cancel:")


@router.message(ProfileEditStates.name, F.text)
async def pf_name_save(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if (message.text or "").startswith("/"):
        return
    user = await ensure_user(session, message.from_user)
    name, err = validate_display_name(message.text or "")
    if err:
        await message.answer(err)
        return
    user.display_name = name
    await state.clear()
    await message.answer("Имя обновлено.", reply_markup=main_menu_keyboard(user.account_kind))


@router.callback_query(F.data == "pf:p")
async def cb_pf_phone(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(ProfileEditStates.waiting_phone_contact)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Отправьте номер контактом Telegram:",
            reply_markup=phone_or_skip_keyboard(),
        )


@router.message(ProfileEditStates.waiting_phone_contact, F.contact)
async def pf_phone_contact(message: Message, state: FSMContext, session: AsyncSession) -> None:
    user = await ensure_user(session, message.from_user)
    if message.contact and message.contact.phone_number:
        user.phone = message.contact.phone_number
    await state.clear()
    await message.answer("Телефон обновлён.", reply_markup=main_menu_keyboard(user.account_kind))


@router.message(ProfileEditStates.waiting_phone_contact, F.text == "⏭ Пропустить телефон")
async def pf_phone_skip(message: Message, state: FSMContext, session: AsyncSession) -> None:
    user = await ensure_user(session, message.from_user)
    await state.clear()
    await message.answer("Ок.", reply_markup=main_menu_keyboard(user.account_kind))


@router.callback_query(F.data == "pf:d")
async def cb_pf_district(callback: CallbackQuery) -> None:
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            f"Выберите район г. <b>{CHELYABINSK_CITY}</b>:",
            reply_markup=district_inline_keyboard(callback_prefix="pf:dist"),
        )


@router.callback_query(F.data.regexp(r"^pf:dist:\d+$"))
async def cb_pf_district_pick(callback: CallbackQuery, session: AsyncSession) -> None:
    idx = int(callback.data.split(":")[2])
    user = await ensure_user(session, callback.from_user)
    if idx < 0 or idx >= len(CHELYABINSK_DISTRICTS):
        await callback.answer("Неверный район.", show_alert=True)
        return
    user.district = format_district(CHELYABINSK_DISTRICTS[idx])
    await callback.answer("Сохранено.")
    if callback.message:
        await callback.message.answer("Район обновлён.")


@router.callback_query(F.data == "pf:nf")
async def cb_pf_notifications(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await ensure_user(session, callback.from_user)
    settings = merged_notification_settings(user.notification_settings)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Нажмите, чтобы включить или выключить тип уведомлений:",
            reply_markup=_nf_kb(settings),
        )


@router.callback_query(F.data.regexp(r"^nf:t:"))
async def cb_nf_toggle(callback: CallbackQuery, session: AsyncSession) -> None:
    key = callback.data.split(":", 2)[2]
    user = await ensure_user(session, callback.from_user)
    settings = merged_notification_settings(user.notification_settings)
    settings[key] = not settings.get(key, True)
    user.notification_settings = settings
    await callback.answer("Сохранено")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=_nf_kb(settings))


@router.callback_query(F.data == "nf:q:toggle")
async def cb_nf_quiet(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await ensure_user(session, callback.from_user)
    settings = merged_notification_settings(user.notification_settings)
    qh = dict(settings.get("quiet_hours") or DEFAULT_NOTIFICATION_SETTINGS["quiet_hours"])
    qh["enabled"] = not qh.get("enabled", False)
    settings["quiet_hours"] = qh
    user.notification_settings = settings
    await callback.answer("Сохранено")
    if callback.message:
        await callback.message.edit_reply_markup(reply_markup=_nf_kb(settings))


@router.message(Command("notifications"))
async def cmd_notifications(message: Message, session: AsyncSession) -> None:
    user = await ensure_user(session, message.from_user)
    settings = merged_notification_settings(user.notification_settings)
    qh = settings.get("quiet_hours") or {}
    await message.answer(
        "Настройки уведомлений. Нажмите кнопку, чтобы переключить:",
        reply_markup=_nf_kb(settings),
    )
    await message.answer(
        f"По умолчанию тихий час: {DEFAULT_NOTIFICATION_SETTINGS['quiet_hours']}",
    )
