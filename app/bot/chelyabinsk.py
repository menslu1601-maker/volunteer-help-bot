"""Районы Челябинска — единственная поддерживаемая география сервиса."""

from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

CHELYABINSK_CITY = "Челябинск"

# 7 административных районов города
CHELYABINSK_DISTRICTS: tuple[str, ...] = (
    "Калининский",
    "Курчатовский",
    "Ленинский",
    "Металлургический",
    "Советский",
    "Тракторозаводский",
    "Центральный",
)


def format_district(district_name: str) -> str:
    """Строка для поля user.district в БД."""
    return f"{CHELYABINSK_CITY}, {district_name}"


def district_inline_keyboard(*, callback_prefix: str) -> InlineKeyboardMarkup:
    """callback_prefix: например reg:dist или pf:dist — к нему добавится :0..6."""
    rows: list[list[InlineKeyboardButton]] = []
    for i, name in enumerate(CHELYABINSK_DISTRICTS):
        rows.append(
            [InlineKeyboardButton(text=name, callback_data=f"{callback_prefix}:{i}")]
        )
    return InlineKeyboardMarkup(inline_keyboard=rows)
