import hashlib
import html
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import database as db
import monitor as mon
from bot_manager import bot_manager

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Shahed Monitor & TG Control Panel", version="2.1.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


async def verify_token(authorization: Optional[str] = Header(default=None)) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Необхідний токен доступу")
    token = authorization.split(" ", 1)[1].strip()
    valid_web_token = (await db.get_setting("web_access_token", "")).strip()
    valid_bot_token = (await db.get_setting("bot_token", "")).strip()
    if token and (token == valid_web_token or (valid_bot_token and token == valid_bot_token)):
        return token
    raise HTTPException(status_code=401, detail="Невірний токен доступу")


class LoginRequest(BaseModel):
    token: str


class SettingsUpdate(BaseModel):
    bot_token: Optional[str] = None
    target_channel: Optional[str] = None
    web_access_token: Optional[str] = None
    monitoring_enabled: Optional[bool] = None
    poll_interval: Optional[int] = None
    keywords: Optional[List[str]] = None
    stop_words: Optional[List[str]] = None
    strip_links: Optional[bool] = None
    strip_mentions: Optional[bool] = None
    post_prefix: Optional[str] = None
    post_suffix: Optional[str] = None
    parse_mode: Optional[str] = None
    alerts_enabled: Optional[bool] = None
    alert_region: Optional[str] = None
    alert_start_template: Optional[str] = None
    alert_end_template: Optional[str] = None
    map_ttl_minutes: Optional[int] = None


class AllowedUserRequest(BaseModel):
    tg_id: int
    label: str = ""
    role: str = "operator"
    is_active: bool = True


class ToggleRequest(BaseModel):
    is_active: bool


class SourceRequest(BaseModel):
    channel_username: str
    title: str = ""


class ManualPostRequest(BaseModel):
    text: str
    use_template: bool = True


class WebhookIngestRequest(BaseModel):
    text: str
    source: str = "webhook"
    bypass_filters: bool = False


@app.api_route("/", methods=["GET", "HEAD"])
async def index() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.post("/api/auth/login")
async def login(payload: LoginRequest):
    token = payload.token.strip()
    valid_web_token = (await db.get_setting("web_access_token", "")).strip()
    valid_bot_token = (await db.get_setting("bot_token", "")).strip()
    if token and (token == valid_web_token or (valid_bot_token and token == valid_bot_token)):
        return {"ok": True}
    raise HTTPException(status_code=401, detail="Невірний токен доступу")


@app.get("/api/dashboard", dependencies=[Depends(verify_token)])
async def get_dashboard():
    settings = await db.get_all_settings()
    stats = await db.get_stats()
    recent_posts = await db.get_recent_posts(12)
    logs = await db.get_logs(40)
    sources = await db.list_sources()
    allowed_users = await db.list_allowed_users()
    map_targets = await db.get_active_map_targets()

    masked_bot = ""
    if settings["bot_token"]:
        bt = settings["bot_token"]
        masked_bot = f"{bt[:8]}...{bt[-6:]}" if len(bt) > 16 else "***"

    return {
        "bot": {
            "status": bot_manager.status,
            "username": bot_manager.bot_username,
            "last_error": bot_manager.last_error,
            "masked_token": masked_bot,
        },
        "stats": stats,
        "settings": settings,
        "sources": sources,
        "allowed_users": allowed_users,
        "recent_posts": recent_posts,
        "map_targets": map_targets,
        "alert_states": mon.CURRENT_ALERT_STATES,
        "logs": logs,
    }


@app.put("/api/settings", dependencies=[Depends(verify_token)])
async def save_settings(payload: SettingsUpdate):
    updates = {k: v for k, v in payload.model_dump().items() if v is not None}
    token_changed = "bot_token" in updates
    await db.update_settings(updates)
    await db.add_log("INFO", "web", "Налаштування оновлено через веб-панель")
    if token_changed:
        await bot_manager.start()
    return {"ok": True, "bot_status": bot_manager.status}


@app.post("/api/bot/restart", dependencies=[Depends(verify_token)])
async def restart_bot():
    await bot_manager.start()
    return {
        "ok": bot_manager.status == "running",
        "status": bot_manager.status,
        "username": bot_manager.bot_username,
        "last_error": bot_manager.last_error,
    }


@app.post("/api/sources/scan", dependencies=[Depends(verify_token)])
async def scan_now():
    try:
        count = await mon.scan_recent_posts(bot_manager.get_bot, count=3)
        return {"ok": True, "published": count}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/alerts/test", dependencies=[Depends(verify_token)])
async def test_alert():
    settings = await db.get_all_settings()
    region = settings.get("alert_region", "Вся Україна")
    if region.lower() in ("", "вся україна", "all", "*"):
        region = "Рівненська область"
    else:
        region = region.split(",")[0].strip()
    msg = settings.get("alert_start_template", "").replace(
        "{region}", html.escape(region)
    )
    try:
        await mon.publish_text_to_channel(
            bot_manager.get_bot(), settings["target_channel"], msg, "HTML"
        )
        await db.add_log("SUCCESS", "alert", f"Тест тривоги ({region}) надіслано")
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/posts/manual", dependencies=[Depends(verify_token)])
async def send_manual_post(payload: ManualPostRequest):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Текст не може бути порожнім")
    settings = await db.get_all_settings()
    final_text = (
        mon.format_channel_post(
            text, settings["post_prefix"], settings["post_suffix"], settings["parse_mode"]
        )
        if payload.use_template
        else text
    )
    try:
        await mon.publish_text_to_channel(
            bot_manager.get_bot(),
            settings["target_channel"],
            final_text,
            settings["parse_mode"],
        )
        msg_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        await db.mark_hash_posted(msg_hash, "web_manual", text)
        ttl_min = int(settings.get("map_ttl_minutes", 25))
        heading, drone_type = mon.extract_heading_and_type(text)
        for loc_name, lat, lng in mon.extract_map_targets(text):
            await db.add_map_target(
                loc_name,
                lat,
                lng,
                text,
                "manual",
                ttl_min,
                heading=heading,
                drone_type=drone_type,
            )
        await db.add_log("SUCCESS", "web", "Ручний пост опубліковано в ТГК")
        return {"ok": True}
    except Exception as exc:
        await db.add_log("ERROR", "web", f"Помилка публікації: {exc}")
        raise HTTPException(status_code=500, detail=str(exc))


@app.post("/api/users", dependencies=[Depends(verify_token)])
async def add_or_update_user(payload: AllowedUserRequest):
    await db.upsert_allowed_user(
        payload.tg_id, payload.label.strip(), payload.role, payload.is_active
    )
    await db.add_log(
        "INFO",
        "access",
        f"Додано/оновлено доступ у ЛС для TG ID {payload.tg_id} ({payload.label or 'без мітки'})",
    )
    return {"ok": True, "users": await db.list_allowed_users()}


@app.patch("/api/users/{tg_id}", dependencies=[Depends(verify_token)])
async def toggle_user(tg_id: int, payload: ToggleRequest):
    await db.toggle_allowed_user(tg_id, payload.is_active)
    await db.add_log(
        "INFO",
        "access",
        f"Доступ у ЛС для {tg_id} {'увімкнено' if payload.is_active else 'вимкнено'}",
    )
    return {"ok": True, "users": await db.list_allowed_users()}


@app.delete("/api/users/{tg_id}", dependencies=[Depends(verify_token)])
async def remove_user(tg_id: int):
    await db.delete_allowed_user(tg_id)
    await db.add_log("INFO", "access", f"Видалено доступ у ЛС для TG ID {tg_id}")
    return {"ok": True, "users": await db.list_allowed_users()}


@app.post("/api/sources", dependencies=[Depends(verify_token)])
async def create_source(payload: SourceRequest):
    clean = payload.channel_username.strip().lstrip("@")
    if not clean:
        raise HTTPException(status_code=400, detail="Вкажіть username каналу")
    await db.add_source(clean, payload.title.strip())
    await db.add_log("INFO", "sources", f"Додано джерело @{clean}")
    return {"ok": True, "sources": await db.list_sources()}


@app.patch("/api/sources/{source_id}", dependencies=[Depends(verify_token)])
async def toggle_src(source_id: int, payload: ToggleRequest):
    await db.toggle_source(source_id, payload.is_active)
    return {"ok": True, "sources": await db.list_sources()}


@app.delete("/api/sources/{source_id}", dependencies=[Depends(verify_token)])
async def remove_src(source_id: int):
    await db.delete_source(source_id)
    await db.add_log("INFO", "sources", f"Видалено джерело #{source_id}")
    return {"ok": True, "sources": await db.list_sources()}


@app.post("/api/webhook/ingest", dependencies=[Depends(verify_token)])
async def webhook_ingest(payload: WebhookIngestRequest):
    settings = await db.get_all_settings()
    cleaned = mon.clean_post_text(
        payload.text,
        strip_links=settings["strip_links"],
        strip_mentions=settings["strip_mentions"],
    )
    if not cleaned:
        return {"ok": False, "reason": "empty_after_clean"}
    if not payload.bypass_filters:
        matched, reason = mon.matches_filters(
            cleaned, settings["keywords"], settings["stop_words"]
        )
        if not matched:
            return {"ok": False, "reason": reason}
    msg_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
    if await db.is_hash_posted(msg_hash):
        return {"ok": False, "reason": "duplicate"}

    formatted = mon.format_channel_post(
        cleaned, settings["post_prefix"], settings["post_suffix"], settings["parse_mode"]
    )
    await mon.publish_text_to_channel(
        bot_manager.get_bot(),
        settings["target_channel"],
        formatted,
        settings["parse_mode"],
    )
    await db.mark_hash_posted(msg_hash, payload.source, cleaned)
    ttl_min = int(settings.get("map_ttl_minutes", 25))
    heading, drone_type = mon.extract_heading_and_type(cleaned)
    for loc_name, lat, lng in mon.extract_map_targets(cleaned):
        await db.add_map_target(
            loc_name,
            lat,
            lng,
            cleaned,
            payload.source,
            ttl_min,
            heading=heading,
            drone_type=drone_type,
        )
    await db.add_log("SUCCESS", "webhook", f"Опубліковано через webhook ({payload.source})")
    return {"ok": True}
