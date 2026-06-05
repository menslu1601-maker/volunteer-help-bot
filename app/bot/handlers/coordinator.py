from __future__ import annotations

import io
import re
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.bot.states import (
    CoordinatorEditEventStates,
    CoordinatorEditSlotStates,
    CoordinatorEventStates,
    CoordinatorSlotStates,
)
from aiogram.enums import ParseMode

from app.models import EventStatus, Registration, RegistrationStatus, User
from app.services import audit_service
from app.services.event_service import (
    admin_list_events,
    count_confirmed_registrations,
    create_event,
    create_slot,
    delete_slot_if_allowed,
    event_statistics,
    event_volunteers_report_rows,
    load_event_for_admin,
    load_slot_for_admin,
    list_event_types,
    resolve_organization_id_for_coordinator,
    set_event_archived,
    update_event_fields,
    update_slot_times,
)
from app.services.registration_service import (
    CoordinatorRegistrationError,
    coordinator_cancel_registration,
    coordinator_confirm_waitlist_entry,
)
from app.services.user_service import get_user_by_telegram, is_admin

router = Router(name="coordinator")

_CHELYABINSK_TZ = ZoneInfo("Asia/Yekaterinburg")


def _format_slot_local(dt: datetime) -> str:
    return dt.astimezone(_CHELYABINSK_TZ).strftime("%d.%m.%Y %H:%M")


def _format_slot_range(starts: datetime, ends: datetime) -> str:
    return f"{_format_slot_local(starts)} — {_format_slot_local(ends)}"


def _parse_dt(text: str) -> datetime:
    """ISO 8601 или формат ДД.ММ.ГГГГ ЧЧ:ММ / ДД.ММ ЧЧ:ММ (часовой пояс Челябинска)."""
    raw = (text or "").strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        m = re.match(
            r"^(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?(?:[,\s]+(\d{1,2})[:\.](\d{2}))?$",
            raw,
        )
        if not m:
            raise ValueError("unrecognized") from None
        day, month, year_s, hour_s, minute_s = m.groups()
        year = int(year_s) if year_s else datetime.now(_CHELYABINSK_TZ).year
        if not hour_s:
            raise ValueError("need time") from None
        dt = datetime(
            year,
            int(month),
            int(day),
            int(hour_s),
            int(minute_s),
            tzinfo=_CHELYABINSK_TZ,
        )
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_CHELYABINSK_TZ)
    return dt.astimezone(timezone.utc)


def _kb_event_menu(ev_id: int, *, archived: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text="➕ Добавить смену", callback_data=f"s:n:{ev_id}")],
        [
            InlineKeyboardButton(text="📋 Список смен", callback_data=f"e:s:{ev_id}"),
            InlineKeyboardButton(text="✏️ Редактировать", callback_data=f"e:ed:{ev_id}"),
        ],
        [
            InlineKeyboardButton(
                text="📂 В архив" if not archived else "📤 Из архива",
                callback_data=f"e:ar:{ev_id}",
            )
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _kb_slots_list(ev_id: int, slots: list) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=f"#{s.id} {_format_slot_range(s.starts_at, s.ends_at)}",
                callback_data=f"s:o:{s.id}",
            )
        ]
        for s in sorted(slots, key=lambda x: x.starts_at)[:14]
    ]
    rows.append([InlineKeyboardButton(text="➕ Добавить смену", callback_data=f"s:n:{ev_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _reply_event_slots(message: Message, ev, *, empty_hint: str) -> None:
    slots = ev.slots or []
    if not slots:
        await message.answer(
            empty_hint,
            reply_markup=InlineKeyboardMarkup(
                inline_keyboard=[[InlineKeyboardButton(text="➕ Добавить смену", callback_data=f"s:n:{ev.id}")]]
            ),
        )
        return
    await message.answer("Смены события:", reply_markup=_kb_slots_list(ev.id, slots))


def _kb_slot_menu(slot_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="👥 Записи", callback_data=f"s:r:{slot_id}")],
            [
                InlineKeyboardButton(text="✏️ Смена", callback_data=f"s:e:{slot_id}"),
                InlineKeyboardButton(text="❌ Удалить", callback_data=f"s:d:{slot_id}"),
            ],
        ]
    )


def _kb_stats_events(events: list) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=f"{ev.title[:28]}…" if len(ev.title) > 28 else ev.title, callback_data=f"t:p:{ev.id}")]
        for ev in events
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows[:12])


@router.message(Command("coord_events"))
async def cmd_coord_events(message: Message, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, message.from_user.id)
    if not user or not await is_admin(session, user.id):
        await message.answer("Команда только для администратора.")
        return
    evs = await admin_list_events(session)
    if not evs:
        kb = InlineKeyboardMarkup(
            inline_keyboard=[[InlineKeyboardButton(text="➕ Создать событие", callback_data="e:new")]]
        )
        await message.answer("У вас пока нет событий.", reply_markup=kb)
        return
    lines = ["Ваши события (нажмите кнопку ниже или в сообщении):"]
    for ev in evs:
        ar = "архив" if ev.archived else "активно"
        lines.append(f"#{ev.id} — {ev.title} ({ar})")
    kb = [[InlineKeyboardButton(text=f"➕ Создать событие", callback_data="e:new")]]
    for ev in evs[:10]:
        kb.append(
            [InlineKeyboardButton(text=f"#{ev.id} {ev.title[:20]}", callback_data=f"e:o:{ev.id}")]
        )
    await message.answer("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))


@router.callback_query(F.data == "e:new")
async def cb_new_event_start(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.set_state(CoordinatorEventStates.title)
    await callback.answer()
    if callback.message:
        await callback.message.answer("Название события (одним сообщением):")


@router.message(CoordinatorEventStates.title, F.text)
async def ev_title(message: Message, state: FSMContext) -> None:
    if (message.text or "").startswith("/"):
        return
    await state.update_data(ev_title=(message.text or "").strip()[:255])
    await state.set_state(CoordinatorEventStates.description)
    await message.answer("Краткое описание (или «-» пропустить):")


@router.message(CoordinatorEventStates.description, F.text)
async def ev_description(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if (message.text or "").startswith("/"):
        return
    user = await get_user_by_telegram(session, message.from_user.id)
    if not user:
        return
    raw = (message.text or "").strip()
    desc = None if raw in {"", "-"} else raw
    types = await list_event_types(session)
    if not types:
        await message.answer(
            "В системе нет типов событий. Перезапустите бота — справочник создаётся при старте. "
            "Если ошибка повторится: python -m app.seed"
        )
        await state.clear()
        return
    await state.update_data(ev_description=desc)
    rows = [
        [InlineKeyboardButton(text=et.name[:40], callback_data=f"e:t:{et.id}")]
        for et in types[:8]
    ]
    await state.set_state(CoordinatorEventStates.description)
    await message.answer("Выберите тип события:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


# After description we need state for type pick - reuse and add callback
@router.callback_query(F.data.startswith("e:t:"))
async def ev_pick_type(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    type_id = int(callback.data.split(":")[2])
    data = await state.get_data()
    title = data.get("ev_title") or "Без названия"
    desc = data.get("ev_description")
    org_id = await resolve_organization_id_for_coordinator(session, user.id)
    if not org_id:
        await callback.answer("Нет организации.", show_alert=True)
        await state.clear()
        return
    ev = await create_event(
        session,
        coordinator_user_id=user.id,
        organization_id=org_id,
        title=title,
        description=desc,
        event_type_id=type_id,
        status=EventStatus.published,
    )
    await audit_service.log_audit(
        session,
        actor_user_id=user.id,
        action="event_create",
        entity_type="event",
        entity_id=ev.id,
        details={"title": title},
    )
    await state.clear()
    await session.commit()
    await callback.answer("Создано.")
    if callback.message:
        await callback.message.answer(
            f"Событие #{ev.id} создано и опубликовано.\n\n"
            "Нажмите <b>➕ Добавить смену</b>, чтобы волонтёры увидели её в «📅 Смены».",
            parse_mode=ParseMode.HTML,
            reply_markup=_kb_event_menu(ev.id, archived=ev.archived),
        )


@router.callback_query(F.data.regexp(r"^e:o:\d+$"))
async def cb_open_event(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    ev_id = int(callback.data.split(":")[2])
    ev = await load_event_for_admin(session, event_id=ev_id)
    if not ev:
        await callback.answer("Событие не найдено. Откройте /coord_events.", show_alert=True)
        return
    slots = ev.slots or []
    lines = [f"#{ev.id} {ev.title}\nСмен: {len(slots)}, архив: {'да' if ev.archived else 'нет'}"]
    await callback.answer()
    if callback.message:
        await callback.message.answer("\n".join(lines), reply_markup=_kb_event_menu(ev.id, archived=ev.archived))
        await _reply_event_slots(
            callback.message,
            ev,
            empty_hint="У этого события пока нет смен. Добавьте первую кнопкой ниже.",
        )


@router.callback_query(F.data.regexp(r"^e:ar:\d+$"))
async def cb_archive_event(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    ev_id = int(callback.data.split(":")[2])
    ev = await load_event_for_admin(session, event_id=ev_id)
    if not ev:
        await callback.answer("Не найдено.", show_alert=True)
        return
    await set_event_archived(session, ev, archived=not ev.archived)
    await callback.answer("Обновлено.")
    if callback.message:
        await callback.message.answer(
            f"Событие #{ev.id}: {'в архиве' if ev.archived else 'снова активно'}."
        )


@router.callback_query(F.data.regexp(r"^e:ed:\d+$"))
async def cb_edit_event_menu(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    ev_id = int(callback.data.split(":")[2])
    ev = await load_event_for_admin(session, event_id=ev_id)
    if not ev:
        await callback.answer("Не найдено.", show_alert=True)
        return
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="Название", callback_data=f"e:f:{ev_id}:title")],
            [InlineKeyboardButton(text="Описание", callback_data=f"e:f:{ev_id}:description")],
            [InlineKeyboardButton(text="Место", callback_data=f"e:f:{ev_id}:location_text")],
            [
                InlineKeyboardButton(text="Черновик", callback_data=f"e:f:{ev_id}:draft"),
                InlineKeyboardButton(text="Опубликовать", callback_data=f"e:f:{ev_id}:published"),
            ],
        ]
    )
    await callback.answer()
    if callback.message:
        await callback.message.answer("Что меняем?", reply_markup=kb)


@router.callback_query(F.data.regexp(r"^e:f:\d+:(title|description|location_text|draft|published)$"))
async def cb_edit_event_field(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    _, _, ev_id_s, field = callback.data.split(":")
    ev_id = int(ev_id_s)
    ev = await load_event_for_admin(session, event_id=ev_id)
    if not ev:
        await callback.answer("Не найдено.", show_alert=True)
        return
    if field in ("draft", "published"):
        ev.status = EventStatus.draft if field == "draft" else EventStatus.published
        await callback.answer("Статус обновлён.")
        if callback.message:
            await callback.message.answer(f"Статус события: {ev.status.value}.")
        return
    await state.set_state(CoordinatorEditEventStates.value)
    await state.update_data(edit_event_id=ev_id, edit_event_field=field)
    await callback.answer()
    if callback.message:
        lab = {
            "title": "новое название",
            "description": "новое описание (или - очистить)",
            "location_text": "адрес / место",
        }[field]
        await callback.message.answer(f"Пришлите {lab} (или /cancel):")


@router.message(CoordinatorEditEventStates.value, F.text)
async def ev_edit_value(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if (message.text or "").startswith("/"):
        return
    data = await state.get_data()
    ev_id = int(data["edit_event_id"])
    field = data["edit_event_field"]
    user = await get_user_by_telegram(session, message.from_user.id)
    if not user:
        return
    ev = await load_event_for_admin(session, event_id=ev_id)
    if not ev:
        await state.clear()
        return
    val = (message.text or "").strip()
    if field == "title":
        update_event_fields(session, ev, title=val)
    elif field == "description":
        update_event_fields(session, ev, description=None if val == "-" else val)
    elif field == "location_text":
        update_event_fields(session, ev, location_text=val if val != "-" else None)
    await state.clear()
    await message.answer("Сохранено.")


@router.callback_query(F.data.regexp(r"^e:s:\d+$"))
async def cb_event_slots(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    ev_id = int(callback.data.split(":")[2])
    ev = await load_event_for_admin(session, event_id=ev_id)
    if not ev:
        await callback.answer("Событие не найдено. Откройте /coord_events.", show_alert=True)
        return
    await callback.answer()
    if callback.message:
        await _reply_event_slots(
            callback.message,
            ev,
            empty_hint="Смен пока нет. Нажмите «➕ Добавить смену».",
        )


@router.callback_query(F.data.regexp(r"^s:n:\d+$"))
async def cb_slot_new(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    ev_id = int(callback.data.split(":")[2])
    ev = await load_event_for_admin(session, event_id=ev_id)
    if not ev:
        await callback.answer("Не найдено.", show_alert=True)
        return
    await state.set_state(CoordinatorSlotStates.starts)
    await state.update_data(slot_event_id=ev_id)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Когда начинается смена?\n\n"
            "Формат: <code>ДД.ММ.ГГГГ ЧЧ:ММ</code>\n"
            "Пример: <code>07.07.2026 14:00</code>\n"
            "Можно без года: <code>07.07 14:00</code>",
            parse_mode=ParseMode.HTML,
        )


@router.message(CoordinatorSlotStates.starts, F.text)
async def slot_starts(message: Message, state: FSMContext) -> None:
    if (message.text or "").startswith("/"):
        return
    try:
        dt = _parse_dt(message.text or "")
    except ValueError:
        await message.answer(
            "Не удалось разобрать дату. Пример: 07.07.2026 14:00 или 07.07 14:00"
        )
        return
    if dt <= datetime.now(timezone.utc):
        await message.answer("Время начала должно быть в будущем. Укажите дату позже текущего момента.")
        return
    await state.update_data(slot_starts=dt.isoformat())
    await state.set_state(CoordinatorSlotStates.ends)
    await message.answer(
        "Когда заканчивается смена?\n"
        "Тот же формат (например 07.07.2026 17:00) или «-» — тогда +3 часа от начала."
    )


@router.message(CoordinatorSlotStates.ends, F.text)
async def slot_ends(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if (message.text or "").startswith("/"):
        return
    user = await get_user_by_telegram(session, message.from_user.id)
    if not user:
        return
    data = await state.get_data()
    ev_id = int(data["slot_event_id"])
    try:
        starts = _parse_dt(data["slot_starts"])
    except (KeyError, ValueError):
        await state.clear()
        await message.answer("Ошибка данных смены. Начните заново с «Добавить смену».")
        return
    raw = (message.text or "").strip()
    if raw in {"", "-"}:
        ends = starts + timedelta(hours=3)
    else:
        try:
            ends = _parse_dt(raw)
        except ValueError:
            await message.answer("Неверный формат. Пример: 07.07.2026 17:00 или «-».")
            return
    if ends <= starts:
        await message.answer("Окончание должно быть позже начала.")
        return
    slot = await create_slot(
        session,
        event_id=ev_id,
        starts_at=starts,
        ends_at=ends,
        checkin_opens_at=None,
        checkin_closes_at=None,
        skill_ids=None,
    )
    try:
        await audit_service.log_audit(
            session,
            actor_user_id=user.id,
            action="slot_create",
            entity_type="event_slot",
            entity_id=slot.id,
            details={"event_id": ev_id},
        )
    except Exception:
        pass
    await session.commit()
    await state.clear()
    await message.answer(
        f"✅ Смена #{slot.id} создана.\n{_format_slot_range(starts, ends)}\n"
        "Волонтёры увидят её в «📅 Смены».",
        reply_markup=_kb_slot_menu(slot.id),
    )


@router.callback_query(F.data.regexp(r"^s:o:\d+$"))
async def cb_open_slot(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    sid = int(callback.data.split(":")[2])
    slot = await load_slot_for_admin(session, slot_id=sid)
    if not slot:
        await callback.answer("Не найдено.", show_alert=True)
        return
    ev = slot.event
    await callback.answer()
    if callback.message:
        req_c = await count_confirmed_registrations(session, sid)
        await callback.message.answer(
            f"Смена #{sid} — {ev.title if ev else ''}\n"
            f"{_format_slot_range(slot.starts_at, slot.ends_at)}\n"
            f"Записалось: {req_c}",
            reply_markup=_kb_slot_menu(sid),
        )


@router.callback_query(F.data.regexp(r"^s:r:\d+$"))
async def cb_slot_regs(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    sid = int(callback.data.split(":")[2])
    slot = await load_slot_for_admin(session, slot_id=sid)
    if not slot:
        await callback.answer("Не найдено.", show_alert=True)
        return
    stmt = (
        select(Registration, User)
        .join(User, User.id == Registration.user_id)
        .where(Registration.slot_id == sid, Registration.status != RegistrationStatus.cancelled)
        .order_by(Registration.status.desc(), Registration.id)
    )
    rows = list((await session.execute(stmt)).all())
    await callback.answer()
    if not rows:
        if callback.message:
            await callback.message.answer("Пока никто не записан.")
        return
    conf_lines: list[str] = []
    wait_lines: list[str] = []
    kb_rows: list[list[InlineKeyboardButton]] = []
    for reg, u in rows:
        label = f"{reg.id}: {u.display_name or u.telegram_id} ({reg.status.value})"
        if reg.status == RegistrationStatus.confirmed:
            conf_lines.append(label)
            kb_rows.append(
                [InlineKeyboardButton(text=f"❌ отм. #{reg.id}", callback_data=f"r:x:{reg.id}")]
            )
        elif reg.status == RegistrationStatus.waitlist:
            wait_lines.append(label)
            kb_rows.append(
                [
                    InlineKeyboardButton(text=f"✅ взять #{reg.id}", callback_data=f"r:c:{reg.id}"),
                    InlineKeyboardButton(text=f"❌ отм. #{reg.id}", callback_data=f"r:x:{reg.id}"),
                ]
            )
    text_parts = []
    if conf_lines:
        text_parts.append("ПОДТВЕРЖДЕНЫ:\n" + "\n".join(conf_lines))
    if wait_lines:
        text_parts.append("ЛИСТ ОЖИДАНИЯ:\n" + "\n".join(wait_lines))
    if callback.message:
        await callback.message.answer(
            "\n\n".join(text_part for text_part in text_parts if text_part),
            reply_markup=InlineKeyboardMarkup(inline_keyboard=kb_rows[:20]) if kb_rows else None,
        )


@router.callback_query(F.data.regexp(r"^r:c:\d+$"))
async def cb_reg_confirm(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    rid = int(callback.data.split(":")[2])
    try:
        await coordinator_confirm_waitlist_entry(session, coordinator_user_id=user.id, registration_id=rid)
    except CoordinatorRegistrationError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await callback.answer("Подтверждено.")


@router.callback_query(F.data.regexp(r"^r:x:\d+$"))
async def cb_reg_cancel_coord(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    rid = int(callback.data.split(":")[2])
    try:
        await coordinator_cancel_registration(session, coordinator_user_id=user.id, registration_id=rid)
    except CoordinatorRegistrationError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await callback.answer("Запись отменена.")


@router.callback_query(F.data.regexp(r"^s:d:\d+$"))
async def cb_slot_delete(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    sid = int(callback.data.split(":")[2])
    slot = await load_slot_for_admin(session, slot_id=sid)
    if not slot:
        await callback.answer("Не найдено.", show_alert=True)
        return
    try:
        await delete_slot_if_allowed(session, slot)
    except ValueError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await callback.answer("Удалено.")
    if callback.message:
        await callback.message.answer(f"Смена #{sid} удалена.")


@router.callback_query(F.data.regexp(r"^s:e:\d+$"))
async def cb_slot_edit_prompt(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    sid = int(callback.data.split(":")[2])
    slot = await load_slot_for_admin(session, slot_id=sid)
    if not slot:
        await callback.answer("Не найдено.", show_alert=True)
        return
    await state.set_state(CoordinatorEditSlotStates.value)
    await state.update_data(edit_slot_id=sid)
    await callback.answer()
    if callback.message:
        await callback.message.answer(
            "Пришлите новое время ОДНИМ сообщением, через | :\n"
            "<b>начало | окончание</b>\n"
            "Пример: <code>07.07.2026 14:00 | 07.07.2026 17:00</code>",
            parse_mode=ParseMode.HTML,
        )


@router.message(CoordinatorEditSlotStates.value, F.text)
async def slot_edit_apply(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if (message.text or "").startswith("/"):
        return
    data = await state.get_data()
    sid = int(data["edit_slot_id"])
    user = await get_user_by_telegram(session, message.from_user.id)
    if not user:
        return
    slot = await load_slot_for_admin(session, slot_id=sid)
    if not slot:
        await state.clear()
        return
    txt = (message.text or "").strip()
    try:
        parts = [p.strip() for p in txt.split("|")]
        if len(parts) != 2:
            raise ValueError("нужны два поля: начало | окончание")
        starts = _parse_dt(parts[0])
        ends = _parse_dt(parts[1])
        if ends <= starts:
            raise ValueError("окончание должно быть позже начала")
        await update_slot_times(
            session,
            slot,
            starts_at=starts,
            ends_at=ends,
            signup_deadline_at=starts,
        )
    except (ValueError, IndexError) as e:
        await message.answer(f"Не удалось применить: {e}")
        return
    await state.clear()
    await message.answer("Смена обновлена.")


@router.message(Command("coord_stats"))
async def cmd_coord_stats(message: Message, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, message.from_user.id)
    if not user or not await is_admin(session, user.id):
        await message.answer("Только для администратора.")
        return
    evs = await admin_list_events(session)
    if not evs:
        await message.answer("Нет событий.")
        return
    await message.answer("Выберите событие для отчёта:", reply_markup=_kb_stats_events(evs))


@router.callback_query(F.data.regexp(r"^t:p:\d+$"))
async def cb_stats_pick(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    eid = int(callback.data.split(":")[2])
    ev = await load_event_for_admin(session, event_id=eid)
    if not ev:
        await callback.answer("Не найдено.", show_alert=True)
        return
    st = await event_statistics(session, event_id=eid)
    await callback.answer()
    lines = [
        f"Событие #{eid} — {ev.title}",
        f"Смен: {st['slots_count']}",
        f"Записалось волонтёров: {st['confirmed']}",
    ]
    kb = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📥 CSV волонтёры", callback_data=f"t:x:{eid}")]]
    )
    if callback.message:
        await callback.message.answer("\n".join(lines), reply_markup=kb)


@router.callback_query(F.data.regexp(r"^t:x:\d+$"))
async def cb_stats_csv(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not await is_admin(session, user.id):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    eid = int(callback.data.split(":")[2])
    ev = await load_event_for_admin(session, event_id=eid)
    if not ev:
        await callback.answer("Не найдено.", show_alert=True)
        return
    rows = await event_volunteers_report_rows(session, event_id=eid)
    buf = io.StringIO()
    buf.write("slot_id;display_name;telegram_id;status;checked_in\n")
    for r in rows:
        buf.write(
            f"{r['slot_id']};{r['display_name']};{r['telegram_id']};{r['status']};{int(r['checked_in'])}\n"
        )
    raw = buf.getvalue().encode("utf-8")
    await callback.answer()
    if callback.message:
        await callback.message.answer_document(
            BufferedInputFile(raw, filename=f"event_{eid}_volunteers.csv"),
            caption=f"Событие #{eid}",
        )