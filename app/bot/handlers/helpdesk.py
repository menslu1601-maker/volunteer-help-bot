from aiogram import F, Router
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.reply_menus import main_menu_keyboard
from app.bot.menu_buttons import MenuButton
from app.bot.states import HelpRequestStates, HelpReviewCommentStates
from app.models import AccountKind, HelpRequest, HelpRequestStatus, ProfileStatus, User
from app.services.help_request_service import (
    HelpRequestError,
    cancel_request_by_beneficiary,
    create_help_request,
    fulfill_request,
    get_request,
    list_beneficiary_requests,
    list_open_requests,
    take_request,
)
from app.services.review_service import submit_help_request_review
from app.services.user_service import ensure_user
from app.services.validation import validate_help_request_details

router = Router(name="helpdesk")

_STATUS_RU = {
    HelpRequestStatus.open: "открыта",
    HelpRequestStatus.taken: "в работе",
    HelpRequestStatus.fulfilled: "выполнена",
    HelpRequestStatus.cancelled: "отменена",
}


def _req_actions_kb(req_id: int, *, for_beneficiary: bool, status: HelpRequestStatus) -> InlineKeyboardMarkup | None:
    if not for_beneficiary:
        return None
    rows = []
    if status in (HelpRequestStatus.open, HelpRequestStatus.taken):
        rows.append(
            [
                InlineKeyboardButton(text="✅ Выполнено", callback_data=f"help:fulfill:{req_id}"),
                InlineKeyboardButton(text="❌ Отменить", callback_data=f"help:cancel:{req_id}"),
            ]
        )
    if rows:
        return InlineKeyboardMarkup(inline_keyboard=rows)
    return None


def _format_request_card(req: HelpRequest, *, index: int | None = None) -> str:
    head = f"Заявка {index} — {req.title}" if index is not None else f"Заявка — {req.title}"
    body = (req.description or "").strip()
    lines = [head, f"Статус: {_STATUS_RU[req.status]}"]
    if body:
        lines.append(body[:500])
    return "\n".join(lines)


def _phone_label(phone: str | None) -> str:
    return phone.strip() if phone and phone.strip() else "не указан"


def _contact_block(*, display_name: str | None, phone: str | None, telegram_id: int, username: str | None) -> str:
    """Контакты с явным Telegram ID (для связи без телефона)."""
    name = (display_name or "—").replace("<", "").replace(">", "")
    lines = [
        f"Имя: {name}",
        f"Telegram ID: <code>{telegram_id}</code>",
    ]
    if username:
        un = username.lstrip("@")
        lines.append(f"Username: @{un}")
    lines.append(f"Телефон: {_phone_label(phone)}")
    return "\n".join(lines)


async def _update_request_message(callback: CallbackQuery, req: HelpRequest) -> None:
    """Обновить карточку заявки после смены статуса."""
    if not callback.message:
        return
    old = callback.message.text or ""
    index: int | None = None
    if old.startswith("Заявка ") and " — " in old.split("\n", 1)[0]:
        try:
            index = int(old.split(" — ", 1)[0].replace("Заявка ", "").strip())
        except ValueError:
            index = None
    new_text = _format_request_card(req, index=index)
    try:
        await callback.message.edit_text(new_text, reply_markup=None)
    except TelegramBadRequest:
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            pass
        await callback.message.answer(new_text)


async def _guard_beneficiary(session: AsyncSession, message: Message) -> bool:
    user = await ensure_user(session, message.from_user)
    if not user.account_kind:
        await message.answer("Сначала /start и выбор роли.")
        return False
    if user.account_kind != AccountKind.beneficiary:
        await message.answer("Заявки на помощь создают только пользователи с ролью «нуждающийся».")
        return False
    if not user.registration_complete or user.profile_status != ProfileStatus.active:
        await message.answer("Сначала завершите регистрацию и согласие (/start).")
        return False
    return True


async def _guard_helper(session: AsyncSession, message: Message) -> bool:
    user = await ensure_user(session, message.from_user)
    if user.account_kind != AccountKind.helper:
        await message.answer("Список заявок для помощников. У вас роль «нуждающийся» — откройте /myrequests.")
        return False
    if not user.registration_complete:
        await message.answer("Сначала завершите регистрацию.")
        return False
    return True


@router.message(Command("newrequest"))
@router.message(F.text == MenuButton.BEN_NEW, StateFilter(None))
async def new_request_start(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if not await _guard_beneficiary(session, message):
        return
    user = await ensure_user(session, message.from_user)
    await state.set_state(HelpRequestStates.waiting_title)
    await message.answer(
        "📝 <b>Создание новой заявки</b>\n\n"
        "Придумайте короткий заголовок (1–2 предложения). "
        "Он будет виден помощникам в общем списке.\n\n"
        "Введите заголовок:",
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu_keyboard(user.account_kind),
    )


@router.message(HelpRequestStates.waiting_title, F.text)
async def new_request_title(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if (message.text or "").startswith("/"):
        return
    await state.update_data(title=(message.text or "").strip()[:255])
    await state.set_state(HelpRequestStates.waiting_description)
    await message.answer(
        "📍 <b>Добавьте подробности</b>\n\n"
        "Чтобы помощникам было проще сориентироваться, заполните три части "
        "через точку с запятой <b>;</b>:\n"
        "<b>Ситуация</b> – что случилось, какая помощь нужна\n"
        "<b>Адрес или район</b> – где находится нуждающийся\n"
        "<b>Удобное время</b> – когда можно прийти на помощь\n\n"
        "Пример:\n"
        "Нужна доставка лекарств; Челябинск, Центральный, ул. Ленина 10; завтра после 18:00\n\n"
        "Если заголовка достаточно, отправьте <b>-</b>",
        parse_mode=ParseMode.HTML,
    )


@router.message(HelpRequestStates.waiting_description, F.text)
async def new_request_description(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if (message.text or "").startswith("/"):
        return
    user = await ensure_user(session, message.from_user)
    data = await state.get_data()
    title = data.get("title") or "Заявка"
    description, err = validate_help_request_details(message.text or "")
    if err:
        await message.answer(err, parse_mode=ParseMode.HTML)
        return
    req = await create_help_request(session, beneficiary_id=user.id, title=title, description=description)
    await session.commit()
    await state.clear()
    await message.answer(
        "✅ Заявка создана!\n"
        "Теперь заявка видна всем помощникам. Как только кто-то откликнется, "
        "вы получите уведомление с его контактами.\n"
        "Вы можете просмотреть свои заявки через кнопку «Мои заявки».",
        reply_markup=main_menu_keyboard(user.account_kind),
    )


@router.message(Command("myrequests"))
@router.message(F.text == MenuButton.BEN_MY, StateFilter(None))
async def my_requests(message: Message, session: AsyncSession) -> None:
    user = await ensure_user(session, message.from_user)
    if user.account_kind != AccountKind.beneficiary:
        await message.answer("Раздел «Мои заявки» только для роли «нуждающийся».")
        return
    rows = await list_beneficiary_requests(session, user_id=user.id)
    if not rows:
        await message.answer(
            "У вас пока нет заявок. Создайте через «📝 Новая заявка».",
            reply_markup=main_menu_keyboard(user.account_kind),
        )
        return
    for i, r in enumerate(rows, start=1):
        await message.answer(
            _format_request_card(r, index=i),
            reply_markup=_req_actions_kb(r.id, for_beneficiary=True, status=r.status),
        )


@router.message(Command("openrequests"))
@router.message(F.text == MenuButton.HELPER_OPEN_REQUESTS, StateFilter(None))
async def open_requests_cmd(message: Message, session: AsyncSession) -> None:
    if not await _guard_helper(session, message):
        return
    rows = await list_open_requests(session, limit=12)
    if not rows:
        await message.answer(
            "Нет открытых заявок. Если вам нужна помощь — /newrequest. "
            "Если вы помощник, загляните позже или уточните у администратора.",
        )
        return
    for r in rows:
        short = (r.description or "").strip()[:300]
        text = f"{r.title}\n{short}" if short else r.title
        kb = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="🙋 Взять в работу", callback_data=f"help:take:{r.id}")]]
        )
        await message.answer(text, reply_markup=kb)


@router.callback_query(F.data.startswith("help:take:"))
async def cb_take_help(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await ensure_user(session, callback.from_user)
    if user.account_kind != AccountKind.helper:
        await callback.answer("Только для помощников.", show_alert=True)
        return
    req_id = int(callback.data.split(":")[2])
    try:
        req = await take_request(session, request_id=req_id, helper_user_id=user.id)
    except HelpRequestError as e:
        await callback.answer(str(e), show_alert=True)
        return

    beneficiary = await session.get(User, req.beneficiary_id)
    helper_contacts = _contact_block(
        display_name=user.display_name,
        phone=user.phone,
        telegram_id=user.telegram_id,
        username=user.username,
    )
    beneficiary_contacts = (
        _contact_block(
            display_name=beneficiary.display_name,
            phone=beneficiary.phone,
            telegram_id=beneficiary.telegram_id,
            username=beneficiary.username,
        )
        if beneficiary
        else "Контакты нуждающегося недоступны."
    )

    await session.commit()
    await callback.answer("Вы откликнулись на заявку.")

    if beneficiary and beneficiary.telegram_id:
        try:
            await callback.bot.send_message(
                beneficiary.telegram_id,
                "📢 <b>На вашу заявку откликнулись!</b>\n\n"
                "<b>Контакты помощника:</b>\n"
                f"{helper_contacts}\n\n"
                "Свяжитесь по Telegram ID или username.",
                parse_mode=ParseMode.HTML,
            )
        except Exception:
            pass

    helper_kb = None
    if not user.phone:
        helper_kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text="✏️ Добавить телефон в профиль", callback_data="pf:p")],
            ]
        )

    if callback.message:
        await callback.message.reply(
            "✅ <b>Вы откликнулись на заявку</b>\n\n"
            "<b>Контакты нуждающегося:</b>\n"
            f"{beneficiary_contacts}\n\n"
            "Свяжитесь по Telegram ID или username.",
            reply_markup=helper_kb,
            parse_mode=ParseMode.HTML,
        )


@router.callback_query(F.data.startswith("help:fulfill:"))
async def cb_fulfill(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await ensure_user(session, callback.from_user)
    req_id = int(callback.data.split(":")[2])
    await callback.answer("Сохраняю…")
    try:
        await fulfill_request(session, request_id=req_id, actor_user_id=user.id)
        await session.commit()
    except HelpRequestError as e:
        await session.rollback()
        await callback.answer(str(e), show_alert=True)
        return
    except Exception:
        await session.rollback()
        await callback.answer("Не удалось закрыть заявку. Попробуйте ещё раз.", show_alert=True)
        return
    req = await get_request(session, req_id)
    if not req:
        if callback.message:
            await callback.message.answer("Заявка закрыта, но не удалось обновить карточку. Откройте /myrequests.")
        return
    await _update_request_message(callback, req)
    if callback.message:
        await callback.message.answer("✅ Заявка отмечена как выполненная.")


@router.callback_query(F.data.startswith("help:cancel:"))
async def cb_cancel_req(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await ensure_user(session, callback.from_user)
    req_id = int(callback.data.split(":")[2])
    await callback.answer("Сохраняю…")
    try:
        await cancel_request_by_beneficiary(session, request_id=req_id, beneficiary_id=user.id)
        await session.commit()
    except HelpRequestError as e:
        await session.rollback()
        await callback.answer(str(e), show_alert=True)
        return
    req = await get_request(session, req_id)
    if not req:
        await callback.answer("Ошибка: заявка не найдена.", show_alert=True)
        return
    await callback.answer("Заявка отменена.")
    await _update_request_message(callback, req)
    if callback.message:
        await callback.message.answer("❌ Заявка отменена.")


@router.callback_query(F.data.regexp(r"^hrv:\d+:[01]$"))
async def cb_help_review_thumbs(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    _, rid_s, yn = callback.data.split(":")
    rid = int(rid_s)
    user = await ensure_user(session, callback.from_user)
    positive = yn == "1"
    if not positive:
        try:
            await submit_help_request_review(
                session,
                help_request_id=rid,
                reviewer_user_id=user.id,
                is_positive=False,
                comment=None,
            )
        except ValueError as e:
            await callback.answer(str(e), show_alert=True)
            return
        await callback.answer("Спасибо за отклик.")
        if callback.message:
            await callback.message.reply("Отзыв сохранён.")
        return
    await state.set_state(HelpReviewCommentStates.text)
    await state.update_data(hrv_req_id=rid)
    await callback.answer()
    if callback.message:
        await callback.message.reply("Расскажите пару слов о помощи (или «-» пропустить):")


@router.message(HelpReviewCommentStates.text, F.text)
async def help_review_comment(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if (message.text or "").startswith("/"):
        return
    data = await state.get_data()
    rid = int(data["hrv_req_id"])
    user = await ensure_user(session, message.from_user)
    raw = (message.text or "").strip()
    comment = None if raw in {"", "-"} else raw
    try:
        await submit_help_request_review(
            session,
            help_request_id=rid,
            reviewer_user_id=user.id,
            is_positive=True,
            comment=comment,
        )
    except ValueError as e:
        await message.answer(str(e))
        await state.clear()
        return
    await state.clear()
    await message.answer(
        "Спасибо за отзыв! Если вы отметили «помог», помощнику начислены баллы — "
        "их можно посмотреть в /profile (раздел для помощников)."
    )
