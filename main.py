import asyncio
import os
from contextlib import asynccontextmanager

import uvicorn
from dotenv import load_dotenv

load_dotenv()

import database as db
from bot_manager import bot_manager
from monitor import monitor_loop
from web_app import app


@app.get("/health")
async def health():
    return {"status": "ok", "bot": bot_manager.status}


@asynccontextmanager
async def lifespan(_app):
    await db.init_db()
    web_token = await db.get_setting("web_access_token")
    print("=" * 60)
    print("🛰  SHAHED MONITOR BOT & CONTROL PANEL")
    print(f"🔐 Токен для входу в панель: {web_token}")
    print("=" * 60)

    await bot_manager.start()
    stop_event = asyncio.Event()
    monitor_task = asyncio.create_task(
        monitor_loop(bot_manager.get_bot, stop_event)
    )
    try:
        yield
    finally:
        stop_event.set()
        monitor_task.cancel()
        try:
            await monitor_task
        except asyncio.CancelledError:
            pass
        await bot_manager.stop()


app.router.lifespan_context = lifespan

if __name__ == "__main__":
    host = os.getenv("WEB_HOST", "0.0.0.0")
    port = int(os.getenv("PORT") or os.getenv("WEB_PORT") or "8080")
    uvicorn.run(app, host=host, port=port, log_level="info")
