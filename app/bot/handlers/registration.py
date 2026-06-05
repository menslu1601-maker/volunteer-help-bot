from datetime import datetime, timezone



from aiogram import F, Router

from aiogram.filters import Command, StateFilter

from aiogram.fsm.context import FSMContext

from aiogram.types import Message

from sqlalchemy.ext.asyncio import AsyncSession



from app.bot.handlers.common import _consent_name_prompt

from app.bot.keyboards.reply_menus import main_menu_keyboard, phone_or_skip_keyboard

from app.bot.menu_buttons import MenuButton

from app.bot.states import RegistrationStates

from app.models import AccountKind, ProfileStatus

from app.services.user_service import ensure_user

from app.services.validation import validate_display_name



router = Router(name="registration")





async def _complete_registration(

    message: Message, session: AsyncSession, state: FSMContext, user

) -> None:

    user.registration_complete = True

    user.profile_status = ProfileStatus.active

    if user.consent_at is None:

        user.consent_at = datetime.now(timezone.utc)

    await state.clear()

    await session.commit()

    role_tip = (

        "Теперь вы можете оставлять заявки на помощь и следить за ними."

        if user.account_kind == AccountKind.beneficiary

        else "Теперь вы можете записываться на смены и откликаться на заявки."

    )

    await message.answer(

        f"Регистрация завершена. {role_tip}\nИспользуйте кнопки меню внизу.",

        reply_markup=main_menu_keyboard(user.account_kind),

    )





@router.message(Command("register"))

@router.message(F.text == MenuButton.REGISTER, StateFilter(None))

async def start_registration(message: Message, session: AsyncSession, state: FSMContext) -> None:

    st = await state.get_state()

    if st and "HelpRequestStates" in st:

        await message.answer("Сначала завершите создание заявки или отправьте /cancel.")

        return

    if st and "RegistrationStates" in st:

        await state.clear()



    user = await ensure_user(session, message.from_user)

    if not user.account_kind:

        await message.answer("Сначала нажмите /start и выберите роль.")

        return

    if not user.consent_at or user.profile_status != ProfileStatus.active:

        await message.answer("Сначала подтвердите согласие на обработку данных (/start).")

        return

    if user.registration_complete:

        await message.answer(

            "Регистрация уже завершена. Изменить данные можно через /editprofile.",

            reply_markup=main_menu_keyboard(user.account_kind),

        )

        return

    await state.set_state(RegistrationStates.waiting_name)

    await message.answer(

        _consent_name_prompt(),

        reply_markup=main_menu_keyboard(user.account_kind),

    )





@router.message(RegistrationStates.waiting_name, F.text)

async def reg_name(message: Message, session: AsyncSession, state: FSMContext) -> None:

    if (message.text or "").startswith("/"):

        return

    user = await ensure_user(session, message.from_user)

    name, err = validate_display_name(message.text or "")

    if err:

        await message.answer(err)

        return

    user.display_name = name

    await state.set_state(RegistrationStates.waiting_phone)

    await message.answer(

        "Укажите телефон для связи: отправьте контакт кнопкой ниже или нажмите «Пропустить».",

        reply_markup=phone_or_skip_keyboard(),

    )





@router.message(RegistrationStates.waiting_phone, F.contact)

async def reg_phone_contact(message: Message, session: AsyncSession, state: FSMContext) -> None:

    user = await ensure_user(session, message.from_user)

    if message.contact and message.contact.phone_number:

        user.phone = message.contact.phone_number

    await _complete_registration(message, session, state, user)





@router.message(RegistrationStates.waiting_phone, F.text == "⏭ Пропустить телефон")

async def reg_phone_skip(message: Message, session: AsyncSession, state: FSMContext) -> None:

    user = await ensure_user(session, message.from_user)

    await _complete_registration(message, session, state, user)





@router.message(Command("cancel"))

async def cancel_fsm(message: Message, session: AsyncSession, state: FSMContext) -> None:

    user = await ensure_user(session, message.from_user)

    await state.clear()

    kb = main_menu_keyboard(user.account_kind) if user.account_kind else None

    await message.answer("Ввод отменён.", reply_markup=kb)


