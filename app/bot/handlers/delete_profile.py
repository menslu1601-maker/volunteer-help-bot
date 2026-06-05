from aiogram import F, Router
from aiogram.dispatcher.event.bases import SkipHandler
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, ReplyKeyboardRemove
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.menu_buttons import MenuButton
from app.bot.states import DeleteProfileStates
from app.models import ProfileStatus
from app.services.user_delete_service import (
    DeleteUserError,
    count_active_registrations,
    count_beneficiary_openish_requests,
    count_helper_assigned_requests,
    delete_all_user_data,
)
from app.services.user_service import ensure_user as ensure_user_svc

router = Router(name="delete_profile")


def _can_request_delete(user) -> bool:
    return (
        user.account_kind is not None
        and user.consent_at is not None
        and user.profile_status == ProfileStatus.active
        and user.registration_complete
    )


@router.message(Command("cancel"), StateFilter(DeleteProfileStates.awaiting_confirm))
async def cancel_delete_command(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Удаление профиля отменено.")


@router.message(StateFilter(DeleteProfileStates.awaiting_confirm))
async def cancel_delete_and_continue(message: Message, state: FSMContext) -> None:
    """Любое другое сообщение в режиме подтверждения — выходим из режима и отдаём апдейт дальше."""
    await state.clear()
    raise SkipHandler()


@router.message(Command("delete_profile"))
@router.message(F.text == MenuButton.DELETE_PROFILE, StateFilter(None))
async def request_delete_profile(message: Message, session: AsyncSession, state: FSMContext) -> None:
    user = await ensure_user_svc(session, message.from_user)
    if not _can_request_delete(user):
        await message.answer(
            "Удаление профиля доступно после выбора роли, согласия на обработку данных и завершения регистрации. "
            "Нажмите /start."
        )
        return

    reg_n = await count_active_registrations(session, user.id)
    ben_n = await count_beneficiary_openish_requests(session, user.id)
    hlp_n = await count_helper_assigned_requests(session, user.id)

    extra = ""
    if reg_n or ben_n or hlp_n:
        lines = ["", "<b>У вас есть активные данные:</b>"]
        if reg_n:
            lines.append(f"• активные записи на смены или в листе ожидания: {reg_n}")
        if ben_n:
            lines.append(f"• ваши заявки на помощь в работе или открытые: {ben_n}")
        if hlp_n:
            lines.append(f"• заявки, где вы отмечены как помощник: {hlp_n}")
        lines.append("Они будут удалены или сброшены.")
        extra = "\n".join(lines)

    text = (
        "⚠️ <b>ВЫ УДАЛЯЕТЕ ПРОФИЛЬ БЕЗВОЗВРАТНО</b>\n\n"
        "Будут удалены или обнулены связанные с вами данные в боте, в том числе:\n"
        "• аккаунт и контактные данные;\n"
        "• роль и подписки на типы событий;\n"
        "• записи на смены;\n"
        "• заявки на помощь, созданные вами;\n"
        "• отзывы;\n"
        "• отложенные уведомления в очереди.\n\n"
        "<b>Сами события и смены организации не удаляются.</b>\n"
        "Заявки, где вы были назначены помощником, снова станут <b>открытыми</b> для других.\n\n"
        "❗ Это действие <b>нельзя отменить</b>."
        f"{extra}\n\n"
        "Нажимайте «Да» только если вы полностью уверены."
    )

    await state.set_state(DeleteProfileStates.awaiting_confirm)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Да, удалить всё", callback_data="del:confirm")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="del:cancel")],
        ]
    )
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "del:cancel")
async def cb_delete_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("Отменено.")
    if callback.message:
        await callback.message.answer("Удаление профиля отменено. Данные сохранены.")


@router.callback_query(F.data == "del:confirm")
async def cb_delete_confirm(
    callback: CallbackQuery, session: AsyncSession, state: FSMContext
) -> None:
    if await state.get_state() != DeleteProfileStates.awaiting_confirm.state:
        await callback.answer("Сначала запросите удаление: /delete_profile", show_alert=True)
        return

    user = await ensure_user_svc(session, callback.from_user)
    uid = user.id

    try:
        await delete_all_user_data(session, user_id=uid)
    except DeleteUserError as e:
        await callback.answer(str(e)[:200], show_alert=True)
        await state.clear()
        return

    await state.clear()
    await callback.answer("Удалено.")
    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            pass
        try:
            await callback.message.answer(
                "Ваш профиль и связанные данные удалены из бота.\n"
                "Нажмите /start, чтобы снова выбрать роль и пройти настройку.",
                reply_markup=ReplyKeyboardRemove(),
            )
        except TelegramBadRequest:
            await callback.message.answer(
                "Ваш профиль и связанные данные удалены из бота.\n"
                "Нажмите /start, чтобы снова выбрать роль и пройти настройку.",
            )
