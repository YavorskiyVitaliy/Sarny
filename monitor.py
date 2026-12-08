import asyncio
import hashlib
import html
import os
import re
from typing import Any, Dict, List, Set, Tuple

import aiohttp
from bs4 import BeautifulSoup

import database as db


def clean_post_text(
    raw_text: str, strip_links: bool = True, strip_mentions: bool = True
) -> str:
    text = raw_text.strip()
    if strip_links:
        text = re.sub(r"https?://\S+", "", text)
        text = re.sub(r"t\.me/\S+", "", text)
    if strip_mentions:
        text = re.sub(r"@[A-Za-z0-9_]{3,}", "", text)
    lines = [re.sub(r"[ \t]{2,}", " ", line).strip() for line in text.splitlines()]
    cleaned_lines: List[str] = []
    empty_streak = 0
    for line in lines:
        if not line:
            empty_streak += 1
            if empty_streak <= 1:
                cleaned_lines.append("")
        else:
            empty_streak = 0
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines).strip()


def matches_filters(
    text: str, keywords: List[str], stop_words: List[str]
) -> Tuple[bool, str]:
    lowered = text.lower()
    for sw in stop_words:
        sw_clean = sw.strip().lower()
        if sw_clean and sw_clean in lowered:
            return False, f"stop_word:{sw_clean}"
    if not keywords:
        return True, "no_keywords_filter"
    for kw in keywords:
        kw_clean = kw.strip().lower()
        if kw_clean and kw_clean in lowered:
            return True, kw_clean
    return False, "no_keyword_match"


def format_channel_post(
    cleaned_text: str, prefix: str, suffix: str, parse_mode: str = "HTML"
) -> str:
    body = html.escape(cleaned_text) if parse_mode.upper() == "HTML" else cleaned_text
    return f"{prefix}{body}{suffix}".strip()


async def fetch_public_channel_posts(
    session: aiohttp.ClientSession, channel_username: str
) -> List[Tuple[int, str]]:
    url = f"https://t.me/s/{channel_username}"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/125.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "uk-UA,uk;q=0.9,en;q=0.8",
    }
    async with session.get(
        url, headers=headers, timeout=aiohttp.ClientTimeout(total=15)
    ) as resp:
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status} при запиті до {url}")
        page_html = await resp.text()

    soup = BeautifulSoup(page_html, "html.parser")
    results: List[Tuple[int, str]] = []
    for msg_div in soup.select(".tgme_widget_message"):
        data_post = msg_div.get("data-post", "")
        if "/" not in data_post:
            continue
        try:
            post_id = int(data_post.split("/")[-1])
        except ValueError:
            continue

        for reply_block in msg_div.select(".tgme_widget_message_reply"):
            reply_block.decompose()

        text_div = msg_div.select_one(".tgme_widget_message_text")
        if not text_div:
            continue

        for br in text_div.find_all("br"):
            br.replace_with("\n")
        for emoji_img in text_div.find_all("img"):
            emoji_img.replace_with(emoji_img.get("alt", ""))
        for tg_emoji in text_div.find_all("tg-emoji"):
            tg_emoji.replace_with(tg_emoji.get_text())

        raw_text = text_div.get_text()
        if raw_text.strip():
            results.append((post_id, raw_text.strip()))

    results.sort(key=lambda x: x[0])
    return results


async def publish_text_to_channel(
    bot, target_channel: str, text: str, parse_mode: str = "HTML"
) -> None:
    if not bot:
        raise RuntimeError("Бот не ініціалізований (перевірте BOT_TOKEN)")
    if not target_channel:
        raise RuntimeError("Не вказано TARGET_CHANNEL")
    await bot.send_message(
        chat_id=target_channel,
        text=text,
        parse_mode=parse_mode if parse_mode in ("HTML", "Markdown") else None,
        disable_web_page_preview=True,
    )


def _parse_wanted_regions(region_cfg: str) -> List[str]:
    return [r.strip() for r in region_cfg.split(",") if r.strip()]


async def check_air_alerts(
    session: aiohttp.ClientSession,
    bot,
    settings: Dict[str, Any],
    prev_states: Dict[str, bool],
    initialized: bool,
    last_air_alert_post_id: int,
) -> Tuple[Dict[str, bool], bool, int]:
    if not settings.get("alerts_enabled", True):
        return prev_states, initialized, last_air_alert_post_id

    region_cfg = settings.get(
        "alert_region",
        "Сарненський район, Рівненський район, Житомирська область",
    ).strip()
    all_ukraine = region_cfg.lower() in ("", "вся україна", "all", "*")
    wanted_list = _parse_wanted_regions(region_cfg)
    wanted_lower = {r.lower() for r in wanted_list}
    target_channel = settings["target_channel"].strip()

    alerts_token = os.getenv("ALERTS_IN_UA_TOKEN", "").strip()
    if alerts_token:
        try:
            url = f"https://api.alerts.in.ua/v1/alerts/active.json?token={alerts_token}"
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    return prev_states, initialized, last_air_alert_post_id
                data = await resp.json(content_type=None)

            active_titles: Set[str] = {
                a.get("location_title", "").strip().lower()
                for a in data.get("alerts", [])
                if a.get("location_title")
            }
            new_states: Dict[str, bool] = {}
            for r in wanted_list:
                is_active = r.lower() in active_titles
                old_active = prev_states.get(r)
                if initialized and old_active is not None and is_active != old_active:
                    tpl = (
                        settings.get("alert_start_template", "")
                        if is_active
                        else settings.get("alert_end_template", "")
                    )
                    msg = tpl.replace("{region}", html.escape(r))
                    await publish_text_to_channel(bot, target_channel, msg, "HTML")
                    await db.add_log(
                        "SUCCESS",
                        "alert",
                        f"{'Тривога' if is_active else 'Відбій'} ({r}) -> {target_channel}",
                    )
                    await asyncio.sleep(0.35)
                new_states[r] = is_active
            return new_states, True, last_air_alert_post_id
        except Exception as exc:
            await db.add_log("WARN", "alert", f"Помилка alerts.in.ua API: {exc}")
            return prev_states, initialized, last_air_alert_post_id

    new_states = dict(prev_states)
    try:
        async with session.get(
            "https://ubilling.net.ua/aerialalerts/",
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            if resp.status == 200:
                data = await resp.json(content_type=None)
                for region_name, info in data.get("states", {}).items():
                    if not all_ukraine and region_name.lower() not in wanted_lower:
                        continue
                    is_active = bool(info.get("enabled", False))
                    old_active = prev_states.get(region_name)
                    if initialized and old_active is not None and is_active != old_active:
                        tpl = (
                            settings.get("alert_start_template", "")
                            if is_active
                            else settings.get("alert_end_template", "")
                        )
                        msg = tpl.replace("{region}", html.escape(region_name))
                        await publish_text_to_channel(bot, target_channel, msg, "HTML")
                        await db.add_log(
                            "SUCCESS",
                            "alert",
                            f"{'Тривога' if is_active else 'Відбій'} ({region_name}) -> {target_channel}",
                        )
                        await asyncio.sleep(0.35)
                    new_states[region_name] = is_active
    except Exception as exc:
        await db.add_log("WARN", "alert", f"Помилка перевірки областей: {exc}")

    district_targets = [r for r in wanted_list if "район" in r.lower()]
    if district_targets:
        try:
            posts = await fetch_public_channel_posts(session, "air_alert_ua")
            if posts:
                if last_air_alert_post_id == 0:
                    last_air_alert_post_id = posts[-1][0]
                else:
                    for post_id, text in posts:
                        if post_id <= last_air_alert_post_id:
                            continue
                        last_air_alert_post_id = post_id
                        low = text.lower()
                        for dist in district_targets:
                            if dist.lower() not in low:
                                continue
                            is_end = "відбій" in low
                            is_start = "повітряна тривога" in low and not is_end
                            if is_start or is_end:
                                tpl = (
                                    settings.get("alert_start_template", "")
                                    if is_start
                                    else settings.get("alert_end_template", "")
                                )
                                msg = tpl.replace("{region}", html.escape(dist))
                                await publish_text_to_channel(
                                    bot, target_channel, msg, "HTML"
                                )
                                await db.add_log(
                                    "SUCCESS",
                                    "alert",
                                    f"{'Тривога' if is_start else 'Відбій'} ({dist}) -> {target_channel}",
                                )
                                await asyncio.sleep(0.35)
        except Exception as exc:
            await db.add_log("WARN", "alert", f"Помилка перевірки районів: {exc}")

    return new_states, True, last_air_alert_post_id


async def _process_posts(
    bot,
    settings: Dict[str, Any],
    username: str,
    posts: List[Tuple[int, str]],
) -> int:
    published_count = 0
    target_channel = settings["target_channel"].strip()
    for _post_id, raw_text in posts:
        cleaned = clean_post_text(
            raw_text,
            strip_links=settings["strip_links"],
            strip_mentions=settings["strip_mentions"],
        )
        if not cleaned:
            continue

        matched, reason = matches_filters(
            cleaned, settings["keywords"], settings["stop_words"]
        )
        if not matched:
            continue

        msg_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
        if await db.is_hash_posted(msg_hash):
            continue

        formatted = format_channel_post(
            cleaned,
            settings["post_prefix"],
            settings["post_suffix"],
            settings["parse_mode"],
        )
        await publish_text_to_channel(
            bot, target_channel, formatted, settings["parse_mode"]
        )
        await db.mark_hash_posted(msg_hash, f"@{username}", cleaned)
        await db.add_log(
            "SUCCESS",
            "publish",
            f"Опубліковано з @{username} (збіг: {reason}) -> {target_channel}",
        )
        published_count += 1
    return published_count


async def scan_recent_posts(get_bot_fn, count: int = 3) -> int:
    settings = await db.get_all_settings()
    bot = get_bot_fn()
    target_channel = settings.get("target_channel", "").strip()
    if not bot or not target_channel:
        raise RuntimeError("Не підключено бота або не вказано TARGET_CHANNEL")

    sources = [s for s in await db.list_sources() if s["is_active"]]
    total_published = 0
    async with aiohttp.ClientSession() as session:
        for src in sources:
            username = src["channel_username"]
            posts = await fetch_public_channel_posts(session, username)
            if not posts:
                continue
            await db.update_source_last_post(src["id"], posts[-1][0])
            total_published += await _process_posts(
                bot, settings, username, posts[-count:]
            )
    return total_published


async def monitor_loop(get_bot_fn, stop_event: asyncio.Event) -> None:
    await db.add_log("INFO", "monitor", "Фоновий цикл моніторингу запущено")
    prev_alert_states: Dict[str, bool] = {}
    alerts_initialized = False
    last_air_alert_post_id = 0

    async with aiohttp.ClientSession() as session:
        while not stop_event.is_set():
            try:
                settings = await db.get_all_settings()
                interval = max(10, int(settings.get("poll_interval", 20)))

                if not settings.get("monitoring_enabled", True):
                    await asyncio.sleep(3)
                    continue

                bot = get_bot_fn()
                target_channel = settings.get("target_channel", "").strip()
                if not bot or not target_channel:
                    await asyncio.sleep(5)
                    continue

                (
                    prev_alert_states,
                    alerts_initialized,
                    last_air_alert_post_id,
                ) = await check_air_alerts(
                    session,
                    bot,
                    settings,
                    prev_alert_states,
                    alerts_initialized,
                    last_air_alert_post_id,
                )

                sources = await db.list_sources()
                active_sources = [s for s in sources if s["is_active"]]

                for src in active_sources:
                    if stop_event.is_set():
                        break
                    username = src["channel_username"]
                    last_id = src["last_post_id"]
                    try:
                        posts = await fetch_public_channel_posts(session, username)
                        if not posts:
                            continue

                        if last_id == 0:
                            newest_id = posts[-1][0]
                            await db.update_source_last_post(src["id"], newest_id)
                            await _process_posts(bot, settings, username, posts[-1:])
                            await db.add_log(
                                "INFO",
                                "monitor",
                                f"Ініціалізовано @{username}, останній пост #{newest_id}",
                            )
                            continue

                        new_posts = [p for p in posts if p[0] > last_id]
                        if new_posts:
                            await db.update_source_last_post(src["id"], new_posts[-1][0])
                            await _process_posts(bot, settings, username, new_posts)
                    except Exception as exc:
                        await db.add_log(
                            "WARN",
                            "monitor",
                            f"Помилка читання @{username}: {exc}",
                        )

                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass
            except Exception as exc:
                await db.add_log("ERROR", "monitor", f"Збій циклу моніторингу: {exc}")
                await asyncio.sleep(5)
