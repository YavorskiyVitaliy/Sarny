import json
import os
import secrets
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import aiosqlite

DB_PATH = os.getenv("DB_PATH", "bot_data.db")

DEFAULT_SETTINGS = {
    "bot_token": os.getenv("BOT_TOKEN", ""),
    "target_channel": os.getenv("TARGET_CHANNEL", ""),
    "web_access_token": os.getenv("WEB_ACCESS_TOKEN", "") or secrets.token_urlsafe(24),
    "monitoring_enabled": "true",
    "poll_interval": "20",
    "keywords": json.dumps(
        [
            "шахед",
            "шахеди",
            "шахедів",
            "бпла",
            "реактивний бпла",
            "реактивні бпла",
            "shahed",
            "ударний дрон",
            "дрон",
            "дрони",
            "безпілотник",
            "мопед",
            "пуски",
            "курсом на",
        ],
        ensure_ascii=False,
    ),
    "stop_words": json.dumps(
        [
            "реклама",
            "підписатися",
            "підпишись",
            "збір",
            "розіграш",
            "крипта",
            "казино",
        ],
        ensure_ascii=False,
    ),
    "strip_links": "true",
    "strip_mentions": "true",
    "post_prefix": "⚠️ <b>УВАГА! МОНІТОРИНГ БПЛА</b>\n\n",
    "post_suffix": "\n\n📡 <i>Оперативне інформування</i>",
    "parse_mode": "HTML",
    "alerts_enabled": "true",
    "alert_region": os.getenv("ALERT_REGION", "Вся Україна"),
    "alert_start_template": "🔴 <b>ПОВІТРЯНА ТРИВОГА!</b>\n📍 <b>{region}</b>\n\nПросимо негайно пройти в укриття!",
    "alert_end_template": "🟢 <b>ВІДБІЙ ПОВІТРЯНОЇ ТРИВОГИ</b>\n📍 <b>{region}</b>",
    "map_ttl_minutes": "25",
}


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS allowed_users (
                tg_id INTEGER PRIMARY KEY,
                label TEXT NOT NULL DEFAULT '',
                role TEXT NOT NULL DEFAULT 'operator',
                is_active INTEGER NOT NULL DEFAULT 1,
                added_at TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_username TEXT UNIQUE NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                last_post_id INTEGER NOT NULL DEFAULT 0,
                added_at TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS posted_hashes (
                msg_hash TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                preview TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS map_targets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                location_name TEXT NOT NULL,
                lat REAL NOT NULL,
                lng REAL NOT NULL,
                heading INTEGER NOT NULL DEFAULT 270,
                drone_type TEXT NOT NULL DEFAULT 'БпЛА Shahed',
                text TEXT NOT NULL,
                source TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            )
            """
        )
        for col_sql in (
            "ALTER TABLE map_targets ADD COLUMN heading INTEGER NOT NULL DEFAULT 270",
            "ALTER TABLE map_targets ADD COLUMN drone_type TEXT NOT NULL DEFAULT 'БпЛА Shahed'",
        ):
            try:
                await db.execute(col_sql)
            except Exception:
                pass

        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                level TEXT NOT NULL,
                category TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )

        for k, v in DEFAULT_SETTINGS.items():
            await db.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (k, v),
            )
        await db.commit()


async def get_setting(key: str, default: str = "") -> str:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT value FROM settings WHERE key = ?", (key,)
        ) as cursor:
            row = await cursor.fetchone()
            return row[0] if row else default


async def get_all_settings() -> Dict[str, Any]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT key, value FROM settings") as cursor:
            rows = await cursor.fetchall()
    data = {k: v for k, v in rows}
    return {
        "bot_token": data.get("bot_token", ""),
        "target_channel": data.get("target_channel", ""),
        "web_access_token": data.get("web_access_token", ""),
        "monitoring_enabled": data.get("monitoring_enabled", "true") == "true",
        "poll_interval": int(data.get("poll_interval", "20")),
        "keywords": json.loads(data.get("keywords", "[]")),
        "stop_words": json.loads(data.get("stop_words", "[]")),
        "strip_links": data.get("strip_links", "true") == "true",
        "strip_mentions": data.get("strip_mentions", "true") == "true",
        "post_prefix": data.get("post_prefix", ""),
        "post_suffix": data.get("post_suffix", ""),
        "parse_mode": data.get("parse_mode", "HTML"),
        "alerts_enabled": data.get("alerts_enabled", "true") == "true",
        "alert_region": data.get("alert_region", "Вся Україна"),
        "alert_start_template": data.get(
            "alert_start_template", DEFAULT_SETTINGS["alert_start_template"]
        ),
        "alert_end_template": data.get(
            "alert_end_template", DEFAULT_SETTINGS["alert_end_template"]
        ),
        "map_ttl_minutes": int(data.get("map_ttl_minutes", "25")),
    }


async def update_settings(updates: Dict[str, Any]) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        for k, v in updates.items():
            if isinstance(v, bool):
                val = "true" if v else "false"
            elif isinstance(v, (list, dict)):
                val = json.dumps(v, ensure_ascii=False)
            else:
                val = str(v)
            await db.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (k, val),
            )
        await db.commit()


async def list_allowed_users() -> List[Dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT tg_id, label, role, is_active, added_at FROM allowed_users ORDER BY added_at DESC"
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "tg_id": r["tg_id"],
                    "label": r["label"],
                    "role": r["role"],
                    "is_active": bool(r["is_active"]),
                    "added_at": r["added_at"],
                }
                for r in rows
            ]


async def is_user_allowed(tg_id: int) -> Optional[Dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT tg_id, label, role, is_active FROM allowed_users WHERE tg_id = ? AND is_active = 1",
            (tg_id,),
        ) as cursor:
            row = await cursor.fetchone()
            if not row:
                return None
            return {
                "tg_id": row["tg_id"],
                "label": row["label"],
                "role": row["role"],
            }


async def upsert_allowed_user(
    tg_id: int, label: str = "", role: str = "operator", is_active: bool = True
) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO allowed_users (tg_id, label, role, is_active, added_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(tg_id) DO UPDATE SET
                label = excluded.label,
                role = excluded.role,
                is_active = excluded.is_active
            """,
            (tg_id, label, role, 1 if is_active else 0, now),
        )
        await db.commit()


async def toggle_allowed_user(tg_id: int, is_active: bool) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE allowed_users SET is_active = ? WHERE tg_id = ?",
            (1 if is_active else 0, tg_id),
        )
        await db.commit()


async def delete_allowed_user(tg_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM allowed_users WHERE tg_id = ?", (tg_id,))
        await db.commit()


async def list_sources() -> List[Dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, channel_username, title, is_active, last_post_id, added_at FROM sources ORDER BY id DESC"
        ) as cursor:
            rows = await cursor.fetchall()
            return [
                {
                    "id": r["id"],
                    "channel_username": r["channel_username"],
                    "title": r["title"],
                    "is_active": bool(r["is_active"]),
                    "last_post_id": r["last_post_id"],
                    "added_at": r["added_at"],
                }
                for r in rows
            ]


async def add_source(channel_username: str, title: str = "") -> None:
    clean = channel_username.strip().lstrip("@")
    if "t.me/" in clean:
        clean = clean.split("t.me/")[-1].split("/")[0]
    now = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT OR IGNORE INTO sources (channel_username, title, is_active, last_post_id, added_at)
            VALUES (?, ?, 1, 0, ?)
            """,
            (clean, title or f"@{clean}", now),
        )
        await db.commit()


async def toggle_source(source_id: int, is_active: bool) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE sources SET is_active = ? WHERE id = ?",
            (1 if is_active else 0, source_id),
        )
        await db.commit()


async def update_source_last_post(source_id: int, last_post_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "UPDATE sources SET last_post_id = ? WHERE id = ?",
            (last_post_id, source_id),
        )
        await db.commit()


async def delete_source(source_id: int) -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        await db.commit()


async def is_hash_posted(msg_hash: str) -> bool:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute(
            "SELECT 1 FROM posted_hashes WHERE msg_hash = ?", (msg_hash,)
        ) as cursor:
            return (await cursor.fetchone()) is not None


async def mark_hash_posted(msg_hash: str, source: str, preview: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT OR IGNORE INTO posted_hashes (msg_hash, source, preview, created_at) VALUES (?, ?, ?, ?)",
            (msg_hash, source, preview[:240], now),
        )
        await db.commit()


async def get_recent_posts(limit: int = 15) -> List[Dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT msg_hash, source, preview, created_at FROM posted_hashes ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]


async def add_map_target(
    location_name: str,
    lat: float,
    lng: float,
    text: str,
    source: str,
    ttl_minutes: int = 25,
    heading: int = 270,
    drone_type: str = "БпЛА Shahed",
) -> None:
    now_dt = datetime.now()
    exp_dt = now_dt + timedelta(minutes=max(5, ttl_minutes))
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "DELETE FROM map_targets WHERE location_name = ?", (location_name,)
        )
        await db.execute(
            """
            INSERT INTO map_targets (location_name, lat, lng, heading, drone_type, text, source, created_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                location_name,
                lat,
                lng,
                heading,
                drone_type,
                text[:220],
                source,
                now_dt.isoformat(timespec="seconds"),
                exp_dt.isoformat(timespec="seconds"),
            ),
        )
        await db.commit()


async def get_active_map_targets() -> List[Dict[str, Any]]:
    now_str = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("DELETE FROM map_targets WHERE expires_at <= ?", (now_str,))
        await db.commit()
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, location_name, lat, lng, heading, drone_type, text, source, created_at, expires_at FROM map_targets ORDER BY id DESC LIMIT 35"
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]


async def get_stats() -> Dict[str, int]:
    async with aiosqlite.connect(DB_PATH) as db:
        async with db.execute("SELECT COUNT(*) FROM posted_hashes") as c1:
            total_posts = (await c1.fetchone())[0]
        async with db.execute(
            "SELECT COUNT(*) FROM sources WHERE is_active = 1"
        ) as c2:
            active_sources = (await c2.fetchone())[0]
        async with db.execute(
            "SELECT COUNT(*) FROM allowed_users WHERE is_active = 1"
        ) as c3:
            active_admins = (await c3.fetchone())[0]
    return {
        "total_posts": total_posts,
        "active_sources": active_sources,
        "active_admins": active_admins,
    }


async def add_log(level: str, category: str, message: str) -> None:
    now = datetime.now().isoformat(timespec="seconds")
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            "INSERT INTO logs (level, category, message, created_at) VALUES (?, ?, ?, ?)",
            (level.upper(), category, message, now),
        )
        await db.execute(
            "DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT 500)"
        )
        await db.commit()


async def get_logs(limit: int = 60) -> List[Dict[str, Any]]:
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        async with db.execute(
            "SELECT id, level, category, message, created_at FROM logs ORDER BY id DESC LIMIT ?",
            (limit,),
        ) as cursor:
            rows = await cursor.fetchall()
            return [dict(r) for r in rows]
