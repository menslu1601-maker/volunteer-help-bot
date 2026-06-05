from aiogram import F, Router

from aiogram.filters import Command, StateFilter

from aiogram.types import CallbackQuery, Message

from sqlalchemy.ext.asyncio import AsyncSession



from app.bot.keyboards import slot_actions

from app.bot.menu_buttons import MenuButton

from app.models import AccountKind, RegistrationStatus

from app.services import cancel_registration, ensure_user, register_for_slot

from app.services.event_service import list_upcoming_slots

from app.services.rating_service import get_user_rating, level_from_score, level_title

from app.services.registration_service import RegistrationError



router = Router(name="volunteer")





async def show_slots_messages(message: Message, session: AsyncSession) -> None:

    user = await ensure_user(session, message.from_user)

    if user.account_kind != AccountKind.helper:

        await message.answer("Смены доступны только для роли «помощник».")

        return

    if not user.registration_complete:

        await message.answer("Сначала завершите регистрацию (кнопка «✏️ Регистрация»).")

        return

    slots = await list_upcoming_slots(session, helper_user_id=user.id, limit=8)

    if not slots:

        await message.answer(

            "Пока нет опубликованных смен.\n"

            "Загляните позже или уточните у администратора."

        )

        return

    for slot in slots:

        ev = slot.event

        text = (

            f"#{slot.id} — {ev.title}\n"

            f"Когда: {slot.starts_at.astimezone().strftime('%d.%m.%Y %H:%M')} — "
            f"{slot.ends_at.astimezone().strftime('%d.%m.%Y %H:%M')}\n"

            f"Место: {ev.location_text or '—'}"

        )

        await message.answer(text, reply_markup=slot_actions(slot.id))





@router.message(Command("slots"))

async def cmd_slots(message: Message, session: AsyncSession) -> None:

    await show_slots_messages(message, session)





@router.message(F.text == MenuButton.PROFILE, StateFilter(None))

async def menu_profile_button(message: Message, session: AsyncSession) -> None:

    await cmd_profile(message, session)





@router.message(Command("profile"))

async def cmd_profile(message: Message, session: AsyncSession) -> None:

    user = await ensure_user(session, message.from_user)

    kind = (

        "помощник"

        if user.account_kind == AccountKind.helper

        else "нуждающийся"

        if user.account_kind == AccountKind.beneficiary

        else "не выбрана"

    )

    phone = user.phone or "не указан"

    lines = [

        "<b>Личный кабинет</b>",

        f"Роль: {kind}",

        f"Имя: {user.display_name or '—'}",

        f"Телефон: {phone}",

        f"Район: {user.district or '—'}",

        f"Регистрация: {'завершена' if user.registration_complete else 'не завершена'}",

    ]

    if user.account_kind == AccountKind.helper:

        score = await get_user_rating(session, user.id)

        lvl = level_from_score(score)

        lines.append(f"⭐ Баллы: {score} (уровень {lvl} — {level_title(lvl)})")

        lines.append("Баллы начисляются за положительный отзыв по заявке.")

    await message.answer("\n".join(lines))





@router.callback_query(F.data.startswith("slot:reg:"))

async def cb_register(callback: CallbackQuery, session: AsyncSession) -> None:

    user = await ensure_user(session, callback.from_user)

    slot_id = int(callback.data.split(":")[2])

    try:

        reg = await register_for_slot(session, user=user, slot_id=slot_id)

    except RegistrationError as e:

        await callback.answer(str(e), show_alert=True)

        return

    await callback.answer("Готово.")

    if callback.message:

        await callback.message.reply(f"✅ Вы записаны на смену (запись #{reg.id}).")





@router.callback_query(F.data.startswith("slot:cancel:"))

async def cb_cancel(callback: CallbackQuery, session: AsyncSession) -> None:

    user = await ensure_user(session, callback.from_user)

    slot_id = int(callback.data.split(":")[2])

    try:

        await cancel_registration(session, user=user, slot_id=slot_id)

    except RegistrationError as e:

        await callback.answer(str(e), show_alert=True)

        return

    await callback.answer("Запись отменена.")

    if callback.message:

        await callback.message.reply("Запись на смену отменена.")

