from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.states import SkillManageStates
from app.models import AccountKind
from app.services.default_skills import ensure_default_skills
from app.services.skills_service import (
    add_skill_global,
    delete_skill_row,
    list_all_skills,
    rename_skill,
    toggle_user_skill,
    user_skill_ids,
)
from app.services.user_service import ensure_user, get_user_by_telegram, is_admin, is_coordinator

router = Router(name="skills")


@router.message(Command("editskills"))
async def cmd_editskills(message: Message, session: AsyncSession) -> None:
    user = await ensure_user(session, message.from_user)
    if user.account_kind != AccountKind.helper:
        await message.answer("Навыки настраивают помощники (волонтёры).")
        return
    await ensure_default_skills(session)
    skills = await list_all_skills(session)
    if not skills:
        await message.answer("В системе пока нет навыков. Попросите координатора выполнить /manageskills.")
        return
    have = await user_skill_ids(session, user.id)
    rows: list[list[InlineKeyboardButton]] = []
    for s in skills[:40]:
        on = s.id in have
        label = f"🔘 {s.name}" if on else f"⚪ {s.name}"
        rows.append([InlineKeyboardButton(text=label[:64], callback_data=f"sk:t:{s.id}")])
    rows.append([InlineKeyboardButton(text="✅ Готово", callback_data="sk:done")])
    await message.answer("Нажмите, чтобы включить/выключить навык:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data.startswith("sk:t:"))
async def cb_skill_toggle(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await ensure_user(session, callback.from_user)
    if user.account_kind != AccountKind.helper:
        await callback.answer("Только для помощников.", show_alert=True)
        return
    sid = int(callback.data.split(":")[2])
    on = await toggle_user_skill(session, user_id=user.id, skill_id=sid)
    await callback.answer("Вкл" if on else "Выкл")


@router.callback_query(F.data == "sk:done")
async def cb_skills_done(callback: CallbackQuery) -> None:
    await callback.answer("Готово")


@router.message(Command("manageskills"))
async def cmd_manageskills(message: Message, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, message.from_user.id)
    if not user or not (await is_coordinator(session, user.id) or await is_admin(session, user.id)):
        await message.answer("Команда для координаторов и администраторов.")
        return
    await ensure_default_skills(session)
    skills = await list_all_skills(session)
    rows = [[InlineKeyboardButton(text="➕ Добавить навык", callback_data="sk:a:new")]]
    for s in skills[:30]:
        rows.append(
            [
                InlineKeyboardButton(text=f"✏️ {s.name[:16]}", callback_data=f"sk:a:r:{s.id}"),
                InlineKeyboardButton(text=f"❌ {s.id}", callback_data=f"sk:a:d:{s.id}"),
            ]
        )
    await message.answer("Управление справочником навыков:", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@router.callback_query(F.data == "sk:a:new")
async def cb_skill_add_start(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not (await is_coordinator(session, user.id) or await is_admin(session, user.id)):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    await state.set_state(SkillManageStates.add_name)
    await callback.answer()
    if callback.message:
        await callback.message.answer("Название нового навыка (или /cancel):")


@router.message(SkillManageStates.add_name, F.text)
async def skill_add_name(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if (message.text or "").startswith("/"):
        return
    try:
        await add_skill_global(session, name=message.text or "")
    except ValueError as e:
        await message.answer(str(e))
        return
    await state.clear()
    await message.answer("Навык добавлен.")


@router.callback_query(F.data.regexp(r"^sk:a:r:\d+$"))
async def cb_skill_rename_start(callback: CallbackQuery, state: FSMContext, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not (await is_coordinator(session, user.id) or await is_admin(session, user.id)):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    sid = int(callback.data.split(":")[3])
    await state.set_state(SkillManageStates.rename)
    await state.update_data(rename_skill_id=sid)
    await callback.answer()
    if callback.message:
        await callback.message.answer("Новое название навыка:")


@router.message(SkillManageStates.rename, F.text)
async def skill_rename_apply(message: Message, state: FSMContext, session: AsyncSession) -> None:
    if (message.text or "").startswith("/"):
        return
    data = await state.get_data()
    sid = int(data["rename_skill_id"])
    from app.models import Skill

    sk = await session.get(Skill, sid)
    if not sk:
        await state.clear()
        return
    try:
        await rename_skill(session, sk, (message.text or "").strip())
    except Exception:
        await message.answer("Не удалось сохранить (возможно, дубликат имени).")
        return
    await state.clear()
    await message.answer("Переименовано.")


@router.callback_query(F.data.regexp(r"^sk:a:d:\d+$"))
async def cb_skill_delete(callback: CallbackQuery, session: AsyncSession) -> None:
    user = await get_user_by_telegram(session, callback.from_user.id)
    if not user or not (await is_coordinator(session, user.id) or await is_admin(session, user.id)):
        await callback.answer("Нет доступа.", show_alert=True)
        return
    sid = int(callback.data.split(":")[3])
    from app.models import Skill

    sk = await session.get(Skill, sid)
    if not sk:
        await callback.answer("Нет.", show_alert=True)
        return
    try:
        await delete_skill_row(session, sk)
    except ValueError as e:
        await callback.answer(str(e), show_alert=True)
        return
    await callback.answer("Удалено.")
