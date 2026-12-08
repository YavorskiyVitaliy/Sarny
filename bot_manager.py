import asyncio
from typing import Optional

from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage

import database as db
from bot_handlers import router


class BotManager:
    def __init__(self) -> None:
        self.bot: Optional[Bot] = None
        self.dp: Optional[Dispatcher] = None
        self._polling_task: Optional[asyncio.Task] = None
        self.status: str = "stopped"
        self.last_error: str = ""
        self.bot_username: str = ""

    def get_bot(self) -> Optional[Bot]:
        return self.bot

    async def start(self) -> None:
        await self.stop()
        token = (await db.get_setting("bot_token", "")).strip()
        if not token or "ВАШ_ТОКЕН" in token:
            self.status = "no_token"
            self.last_error = "Токен Telegram-бота не вказано"
            await db.add_log("WARN", "bot", self.last_error)
            return

        try:
            self.bot = Bot(token=token)
            me = await self.bot.get_me()
            self.bot_username = f"@{me.username}" if me.username else str(me.id)
            self.dp = Dispatcher(storage=MemoryStorage())
            self.dp.include_router(router)
            self.status = "running"
            self.last_error = ""
            await db.add_log("SUCCESS", "bot", f"Бот {self.bot_username} підключений")
            self._polling_task = asyncio.create_task(self._run_polling())
        except Exception as exc:
            self.status = "error"
            self.last_error = str(exc)
            if self.bot:
                await self.bot.session.close()
                self.bot = None
            await db.add_log("ERROR", "bot", f"Помилка запуску бота: {exc}")

    async def _run_polling(self) -> None:
        try:
            await self.dp.start_polling(
                self.bot,
                allowed_updates=["message", "callback_query"],
                handle_signals=False,
            )
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            self.status = "error"
            self.last_error = str(exc)
            await db.add_log("ERROR", "bot", f"Помилка polling: {exc}")

    async def stop(self) -> None:
        if self._polling_task and not self._polling_task.done():
            self._polling_task.cancel()
            try:
                await self._polling_task
            except asyncio.CancelledError:
                pass
        self._polling_task = None
        if self.bot:
            try:
                await self.bot.session.close()
            except Exception:
                pass
        self.bot = None
        self.dp = None
        self.status = "stopped"
        self.bot_username = ""


bot_manager = BotManager()
