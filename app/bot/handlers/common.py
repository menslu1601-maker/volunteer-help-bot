from datetime import datetime, timezone

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import (
    CONSENT_BUTTON_TEXT,
    ROLE_BENEFICIARY_BUTTON_TEXT,
    ROLE_HELPER_BUTTON_TEXT,
    consent_keyboard,
    role_pick_keyboard,
)
from app.bot.keyboards.reply_menus import clear_reply_keyboard, main_menu_keyboard
from app.bot.states import RegistrationStates
from app.models import AccountKind, ProfileStatus
from app.services.user_service import (
    ensure_user as ensure_user_svc,
    is_admin,
    set_account_kind,
)

router = Router(name="common")

START_MESSAGE = (
    "👋 Здравствуйте! Это <b>VolunteerHelpBot</b> – сервис координации "
    "волонтёрской помощи в Челябинске.\n\n"
    "Вы можете:\n"
    "• создать заявку на помощь;\n"
    "• откликнуться на заявки других;\n"
    "• записаться на волонтёрские смены.\n\n"
    "Для начала выберите вашу роль:"
)


def _role_label_upper(kind: AccountKind) -> str:
    if kind == AccountKind.helper:
        return "ПОМОЩНИК"
    return "НУЖДАЮЩИЙСЯ"


def _consent_after_role_text(kind: AccountKind) -> str:
    return (
        f"✅ Вы выбрали роль: <b>{_role_label_upper(kind)}</b>\n\n"
        "Для продолжения необходимо подтвердить согласие "
        "на обработку персональных данных.\n\n"
        "После подтверждения заполните профиль."
    )


def _kind_ru(kind: AccountKind | None) -> str:
    if kind == AccountKind.helper:
        return "помощник"
    if kind == AccountKind.beneficiary:
        return "нуждающийся"
    return "не выбрана"


async def send_main_dashboard(message: Message, session: AsyncSession, user) -> None:
    assert user.account_kind is not None
    name = user.display_name or "друг"
    kind = _kind_ru(user.account_kind)
    lines = [
        f"👋 <b>Добро пожаловать, {name}!</b>",
        "",
        f"Вы вошли как <b>{kind}</b>.",
        "",
        "📌 <b>Основные действия:</b>",
    ]
    if user.account_kind == AccountKind.helper:
        lines += [
            "• /slots — посмотреть смены",
            "• /openrequests — заявки о помощи",
            "• /profile — мой профиль",
        ]
    else:
        lines += [
            "• /newrequest — создать заявку",
            "• /myrequests — мои заявки",
            "• /profile — мой профиль",
        ]
    if await is_admin(session, user.id):
        lines.append("🧭 /coord_events — управление сменами (админ)")
        lines.append("📊 /export_stats — статистика (админ)")
    await message.answer("\n".join(lines), reply_markup=main_menu_keyboard(user.account_kind))


@router.message(CommandStart())
async def cmd_start(message: Message, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    user = await ensure_user_svc(session, message.from_user)

    if user.account_kind is None:
        await clear_reply_keyboard(message.bot, message.chat.id)
        await message.answer(START_MESSAGE, reply_markup=role_pick_keyboard())
        return

    if not user.consent_at or user.profile_status != ProfileStatus.active:
        await clear_reply_keyboard(message.bot, message.chat.id)
        text = (
            _consent_after_role_text(user.account_kind)
            if user.account_kind is not None
            else "Для работы с сервисом подтвердите согласие на обработку персональных данных."
        )
        await message.answer(text, reply_markup=consent_keyboard())
        return

    if not user.registration_complete:
        await message.answer(
            "Чтобы пользоваться всеми функциями, завершите короткую регистрацию профиля — "
            "нажмите кнопку «✏️ Регистрация» ниже.",
            reply_markup=main_menu_keyboard(user.account_kind),
        )
        return

    await send_main_dashboard(message, session, user)


async def _persist_role_choice(session: AsyncSession, state: FSMContext, user, kind: AccountKind) -> None:
    await state.clear()
    await set_account_kind(session, user, kind)
    # Коммит сразу: следующий callback (согласие) идёт в новой сессии и должен видеть роль в БД.
    # Иначе, пока этот хендлер ждёт Telegram API после выбора роли, согласие читает старые данные.
    await session.commit()


async def _show_consent_after_role(
    *,
    bot: Bot,
    chat_id: int,
    kind: AccountKind,
    message_to_edit: Message | None,
) -> None:
    text = _consent_after_role_text(kind)
    await clear_reply_keyboard(bot, chat_id)

    if message_to_edit is not None:
        try:
            await message_to_edit.edit_text(text, reply_markup=consent_keyboard())
        except TelegramBadRequest:
            await bot.send_message(chat_id, text, reply_markup=consent_keyboard())
    else:
        await bot.send_message(chat_id, text, reply_markup=consent_keyboard())


@router.callback_query(F.data.in_({"role:helper", "role:beneficiary"}))
async def on_role_picked(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    user = await ensure_user_svc(session, callback.from_user)
    kind = AccountKind.helper if callback.data == "role:helper" else AccountKind.beneficiary
    await _persist_role_choice(session, state, user, kind)
    await callback.answer("Роль сохранена.")

    chat_id = callback.message.chat.id if callback.message else callback.from_user.id
    msg = callback.message if isinstance(callback.message, Message) else None
    await _show_consent_after_role(bot=callback.bot, chat_id=chat_id, kind=kind, message_to_edit=msg)


@router.message(
    F.text.in_({ROLE_HELPER_BUTTON_TEXT, ROLE_BENEFICIARY_BUTTON_TEXT}),
    StateFilter(None),
)
async def on_role_picked_as_text(message: Message, session: AsyncSession, state: FSMContext) -> None:
    """То же, что inline «роль», если клиент отправил текст кнопки как сообщение."""
    user = await ensure_user_svc(session, message.from_user)
    if user.account_kind is not None:
        return
    kind = AccountKind.helper if message.text == ROLE_HELPER_BUTTON_TEXT else AccountKind.beneficiary
    await _persist_role_choice(session, state, user, kind)
    await _show_consent_after_role(
        bot=message.bot, chat_id=message.chat.id, kind=kind, message_to_edit=None
    )


def _consent_name_prompt() -> str:
    return (
        "✅ Спасибо за подтверждение!\n\n"
        "Теперь заполните свой профиль. Эти данные увидят только те, "
        "с кем вы свяжетесь через заявки.\n\n"
        "Введите ваше полное имя:"
    )


async def _grant_consent_and_start_profile_questions(
    message: Message | None,
    *,
    session: AsyncSession,
    state: FSMContext,
    user,
) -> None:
    """Сохраняет согласие, переводит FSM к вводу имени и отправляет подсказку (через message.answer)."""
    user.consent_at = datetime.now(timezone.utc)
    user.profile_status = ProfileStatus.active
    await state.set_state(RegistrationStates.waiting_name)
    # Сразу в БД: иначе следующий апдейт (ввод имени / кнопки) читает пользователя без согласия.
    await session.commit()
    if message is not None:
        await message.answer(
            _consent_name_prompt(),
            reply_markup=main_menu_keyboard(user.account_kind),
        )


@router.callback_query(F.data == "consent:accept")
async def on_consent(callback: CallbackQuery, session: AsyncSession, state: FSMContext) -> None:
    await state.clear()
    user = await ensure_user_svc(session, callback.from_user)
    if user.account_kind is None:
        await callback.answer("Сначала выберите роль.", show_alert=True)
        return
    await callback.answer("Сохранено.")
    if callback.message:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            pass
    await _grant_consent_and_start_profile_questions(
        callback.message, session=session, state=state, user=user
    )


@router.message(F.text == CONSENT_BUTTON_TEXT, StateFilter(None))
async def on_consent_as_message(message: Message, session: AsyncSession, state: FSMContext) -> None:
    """Если клиент отдаёт тот же текст как обычное сообщение (reply-клавиатура), обрабатываем так же, как callback."""
    user = await ensure_user_svc(session, message.from_user)
    if user.account_kind is None:
        await message.answer("Сначала нажмите /start и выберите роль.")
        return
    if user.consent_at and user.profile_status == ProfileStatus.active:
        if user.registration_complete:
            await message.answer("Согласие уже получено, регистрация завершена.")
        else:
            await state.set_state(RegistrationStates.waiting_name)
            await message.answer(
                _consent_name_prompt(),
                reply_markup=main_menu_keyboard(user.account_kind),
            )
        return
    await _grant_consent_and_start_profile_questions(message, session=session, state=state, user=user)
