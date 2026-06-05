"""Проверка пользовательского ввода при регистрации и в профиле."""

from __future__ import annotations

import re

_NAME_MIN_LEN = 2
_NAME_MAX_LEN = 100
_NAME_PATTERN = re.compile(r"^[\w\s\-\.'’]+$", re.UNICODE)
_HAS_LETTER = re.compile(r"[a-zA-Zа-яА-ЯёЁ]", re.UNICODE)


def validate_display_name(raw: str) -> tuple[str | None, str | None]:
    """
    Возвращает (нормализованное_имя, текст_ошибки).
    При успехе ошибка = None.
    """
    name = (raw or "").strip()
    if len(name) < _NAME_MIN_LEN:
        return None, "Имя слишком короткое — введите минимум 2 символа."
    if len(name) > _NAME_MAX_LEN:
        return None, f"Слишком длинное имя (максимум {_NAME_MAX_LEN} символов)."
    if not _HAS_LETTER.search(name):
        return None, "Имя должно содержать хотя бы одну букву."
    if not _NAME_PATTERN.match(name):
        return None, "Допустимы только буквы, пробел, дефис и апостроф."
    if name.isdigit():
        return None, "Имя не может состоять только из цифр."
    return name[:255], None


def validate_help_request_details(raw: str) -> tuple[str | None, str | None]:
    """
    Описание заявки: «-» (без подробностей) или три части через «;»:
    ситуация; адрес или район; удобное время.
    """
    text = (raw or "").strip()
    if text in {"", "-"}:
        return None, None
    parts = [p.strip() for p in text.split(";")]
    if len(parts) != 3:
        return None, (
            "Укажите три части через точку с запятой <b>;</b>:\n"
            "<b>Ситуация</b> – что случилось; "
            "<b>адрес или район</b> – где вы находитесь; "
            "<b>удобное время</b> – когда можно помочь.\n\n"
            "Пример:\n"
            "Нужна доставка лекарств; Челябинск, Центральный, ул. Ленина 10; завтра после 18:00\n\n"
            "Если заголовка достаточно, отправьте <b>-</b>"
        )
    labels = ("ситуация", "адрес или район", "удобное время")
    for label, part in zip(labels, parts, strict=True):
        if len(part) < 2:
            return None, f"Часть «{label}» слишком короткая. Напишите хотя бы пару символов."
    return text, None
