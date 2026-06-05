from aiogram import Router
from aiogram.filters import Command
from aiogram.types import BufferedInputFile, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from aiogram.fsm.context import FSMContext

from app.bot.states import EmergencyRequestStates
from app.models import AccountKind, CheckIn, Event, HelpRequestStatus, ProfileStatus, Registration, RegistrationStatus, User
from app.services.help_request_service import create_help_request
from app.services.user_service import get_user_by_telegram, is_admin

router = Router(name="admin")


@router.message(Command("export_stats"))
async def cmd_export_stats(message: Message, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, message.from_user.id)
    if not user or not await is_admin(session, user.id):
        await message.answer("Команда только для администраторов.")
        return

    u_count = await session.scalar(select(func.count()).select_from(User))
    e_count = await session.scalar(select(func.count()).select_from(Event))
    r_conf = await session.scalar(
        select(func.count()).select_from(Registration).where(
            Registration.status == RegistrationStatus.confirmed
        )
    )
    ci = await session.scalar(select(func.count()).select_from(CheckIn))

    text = "\n".join(
        [
            "Сводка:",
            f"users={u_count}",
            f"events={e_count}",
            f"registrations_confirmed={r_conf}",
            f"check_ins={ci}",
        ]
    )
    await message.answer(text)
    csv_lines = ["metric,value", f"users,{u_count}", f"events,{e_count}", f"confirmed,{r_conf}", f"checkins,{ci}"]
    await message.answer_document(
        BufferedInputFile("\n".join(csv_lines).encode("utf-8"), filename="stats.csv"),
        caption="Экспорт CSV",
    )


@router.message(Command("emergency_request"))
async def cmd_emergency_request(message: Message, session: AsyncSession, state: FSMContext) -> None:
    """Экстренная «глобальная» заявка от администратора с рассылкой помощникам."""
    user = await get_user_by_telegram(session, message.from_user.id)
    if not user or not await is_admin(session, user.id):
        await message.answer("Команда только для администраторов.")
        return
    await state.set_state(EmergencyRequestStates.title)
    await message.answer(
        "⚠️ Экстренная заявка.\n"
        "Введите заголовок (одно сообщение), например: «Нужны волонтёры на сортировку гуманитарки»."
    )


@router.message(EmergencyRequestStates.title)
async def emergency_title(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if (message.text or "").startswith("/"):
        return
    title = (message.text or "").strip()[:255]
    if len(title) < 5:
        await message.answer("Слишком коротко. Опишите заголовок подробнее (минимум 5 символов).")
        return
    await state.update_data(title=title)
    await state.set_state(EmergencyRequestStates.description)
    await message.answer(
        "Добавьте детали (адрес/район Челябинска, время, что нужно сделать, контакт). "
        "Или отправьте «-», если достаточно заголовка."
    )


@router.message(EmergencyRequestStates.description)
async def emergency_description(message: Message, session: AsyncSession, state: FSMContext) -> None:
    if (message.text or "").startswith("/"):
        return
    admin = await get_user_by_telegram(session, message.from_user.id)
    if not admin or not await is_admin(session, admin.id):
        await state.clear()
        return
    data = await state.get_data()
    title = data.get("title") or "Экстренная заявка"
    desc_raw = (message.text or "").strip()
    description = None if desc_raw in {"", "-"} else desc_raw

    # Создаём заявку в общем списке.
    req = await create_help_request(session, beneficiary_id=admin.id, title=f"⚠️ {title}", description=description)
    await session.commit()
    await state.clear()

    # Рассылка всем помощникам.
    helpers = await session.execute(
        select(User.telegram_id, User.display_name)
        .where(
            User.account_kind == AccountKind.helper,
            User.registration_complete.is_(True),
            User.profile_status == ProfileStatus.active,
            User.telegram_id.isnot(None),
        )
    )
    rows = list(helpers.all())
    text = (
        "⚠️ <b>Экстренная заявка (Челябинск)</b>\n\n"
        f"<b>{title}</b>\n"
        f"{(description or '')}\n\n"
        f"Заявка в боте: #{req.id} (открытые заявки: /openrequests)"
    )
    sent = 0
    for tid, _name in rows:
        try:
            await message.bot.send_message(int(tid), text)
            sent += 1
        except Exception:
            continue

    await message.answer(f"Готово. Создана заявка #{req.id} и отправлена рассылка помощникам: {sent}.")
