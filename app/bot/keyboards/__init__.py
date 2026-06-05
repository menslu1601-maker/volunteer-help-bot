from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

# Тексты inline-кнопок дублируются в message-хендлерах, если клиент отправляет их как обычный текст.
CONSENT_BUTTON_TEXT = "Принимаю"
ROLE_HELPER_BUTTON_TEXT = "🤝 Я помощник"
ROLE_BENEFICIARY_BUTTON_TEXT = "💬 Мне нужна помощь"


def consent_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=CONSENT_BUTTON_TEXT, callback_data="consent:accept")]
        ]
    )


def role_pick_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=ROLE_HELPER_BUTTON_TEXT, callback_data="role:helper"),
                InlineKeyboardButton(text=ROLE_BENEFICIARY_BUTTON_TEXT, callback_data="role:beneficiary"),
            ],
        ]
    )


def slot_actions(slot_id: int, *, can_cancel: bool = True) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text="Записаться", callback_data=f"slot:reg:{slot_id}")]]
    if can_cancel:
        rows.append([InlineKeyboardButton(text="Отменить запись", callback_data=f"slot:cancel:{slot_id}")])
    return InlineKeyboardMarkup(inline_keyboard=rows)
