from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import KeyboardButton, ReplyKeyboardMarkup, ReplyKeyboardRemove

from app.bot.menu_buttons import MenuButton
from app.models import AccountKind

_log = logging.getLogger(__name__)


async def clear_reply_keyboard(bot: Bot, chat_id: int) -> None:
    """Снять нижнюю reply-клавиатуру перед шагами только с inline-кнопками.

    Одно сообщение с InlineKeyboard не убирает уже показанную постоянную клавиатуру:
    клиент оставляет её снизу, и нажатие может уйти как обычный текст.

    Сброс не критичен: сетевые сбои и прокси не должны ломать сценарий (например /start).
    """
    try:
        # Telegram не принимает «пустой» текст (в т.ч. только zero-width), нужен видимый символ.
        sent = await bot.send_message(chat_id, "·", reply_markup=ReplyKeyboardRemove())
    except TelegramBadRequest:
        return
    except Exception:
        _log.warning(
            "Не удалось снять reply-клавиатуру (сеть/прокси). Основной ответ бота будет отправлен.",
            exc_info=True,
        )
        return
    try:
        await bot.delete_message(chat_id=chat_id, message_id=sent.message_id)
    except TelegramBadRequest:
        pass
    except Exception:
        _log.debug("Не удалось удалить служебное сообщение сброса клавиатуры", exc_info=True)


def main_menu_keyboard(account_kind: AccountKind) -> ReplyKeyboardMarkup:
    if account_kind == AccountKind.beneficiary:
        rows = [
            [KeyboardButton(text=MenuButton.BEN_NEW), KeyboardButton(text=MenuButton.BEN_MY)],
            [KeyboardButton(text=MenuButton.PROFILE), KeyboardButton(text=MenuButton.REGISTER)],
            [KeyboardButton(text=MenuButton.DELETE_PROFILE), KeyboardButton(text=MenuButton.HOME)],
        ]
    else:
        rows = [
            [KeyboardButton(text=MenuButton.HELPER_SLOTS), KeyboardButton(text=MenuButton.HELPER_OPEN_REQUESTS)],
            [KeyboardButton(text=MenuButton.PROFILE), KeyboardButton(text=MenuButton.REGISTER)],
            [KeyboardButton(text=MenuButton.DELETE_PROFILE), KeyboardButton(text=MenuButton.HOME)],
        ]
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def phone_or_skip_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📱 Отправить контакт", request_contact=True)],
            [KeyboardButton(text="⏭ Пропустить телефон")],
        ],
        resize_keyboard=True,
    )
