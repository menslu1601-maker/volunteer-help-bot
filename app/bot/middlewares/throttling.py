import time
from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

class ThrottlingMiddleware(BaseMiddleware):
    def __init__(self, *, rate_limit_sec: float = 0.5) -> None:
        self.rate_limit_sec = rate_limit_sec
        self._last: dict[int, float] = {}

    def _key(self, event: TelegramObject) -> int | None:
        if isinstance(event, Message) and event.from_user:
            return event.from_user.id
        if isinstance(event, CallbackQuery) and event.from_user:
            return event.from_user.id
        return None

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        # Пошаговые сценарии (регистрация, смена, заявка) не ограничиваем —
        # иначе второе сообщение подряд теряется без ответа.
        state = data.get("state")
        if state is not None:
            try:
                if await state.get_state():
                    return await handler(event, data)
            except Exception:
                pass

        key = self._key(event)
        if key is None:
            return await handler(event, data)
        now = time.monotonic()
        last = self._last.get(key, 0.0)
        if now - last < self.rate_limit_sec:
            if isinstance(event, CallbackQuery):
                await event.answer("Слишком часто. Подождите секунду.", show_alert=False)
            elif isinstance(event, Message):
                await event.answer("Слишком часто. Подождите секунду.")
            return None
        self._last[key] = now
        return await handler(event, data)
