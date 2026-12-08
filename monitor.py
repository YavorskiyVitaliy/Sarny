import asyncio
import hashlib
import html
import re
from typing import Any, Dict, List, Set, Tuple

import aiohttp
from bs4 import BeautifulSoup

import database as db

CURRENT_ALERT_STATES: Dict[str, bool] = {}

UKRAINE_LOCATIONS: List[Tuple[str, str, float, float]] = [
    ("Сарни / Сарненський р-н", r"сарн\w*", 51.336, 26.605),
    ("Рівне / Рівненщина", r"рівн\w*", 50.619, 26.251),
    ("Вараш", r"вараш\w*|кузнецовськ\w*", 51.344, 25.850),
    ("Дубно", r"дубн\w*", 50.417, 25.735),
    ("Житомир / Житомирщина", r"житомир\w*", 50.254, 28.658),
    ("Коростень", r"коростен\w*", 50.951, 28.646),
    ("Звягель", r"звягел\w*|новоград-волинськ\w*", 50.592, 27.619),
    ("Бердичів", r"бердич\w*", 49.898, 28.598),
    ("Іршанськ", r"іршанськ\w*", 50.751, 28.723),
    ("Луцьк / Волинь", r"луцьк\w*|волин\w*", 50.747, 25.325),
    ("Ковель", r"ковел\w*", 51.213, 24.713),
    ("Старокостянтинів", r"старокостянтин\w*", 49.756, 27.221),
    ("Шепетівка", r"шепетів\w*", 50.184, 27.064),
    ("Хмельницький", r"хмельницьк\w*", 49.422, 26.987),
    ("Кам'янець-Подільський", r"кам.?янець\w*", 48.680, 26.580),
    ("Київ / Київщина", r"київ\w*|києв\w*", 50.450, 30.523),
    ("Біла Церква", r"біл\w+ церкв\w*", 49.796, 30.116),
    ("Бориспіль", r"борисп\w*", 50.352, 30.956),
    ("Бровари", r"бровар\w*", 50.511, 30.790),
    ("Фастів", r"фаст\w*", 50.075, 29.918),
    ("Обухів", r"обух\w*", 50.110, 30.622),
    ("Вінниця / Вінниччина", r"вінниц\w*|вінничч\w*", 49.233, 28.468),
    ("Жмеринка", r"жмерин\w*", 49.037, 28.112),
    ("Львів / Львівщина", r"львів\w*", 49.839, 24.029),
    ("Стрий", r"стрий\w*", 49.256, 23.850),
    ("Тернопіль", r"тернопіл\w*|тернопіль\w*", 49.553, 25.594),
    ("Івано-Франківськ", r"франківськ\w*", 48.922, 24.711),
    ("Коломия", r"колом\w*", 48.530, 25.040),
    ("Чернівці", r"чернівц\w*|буковин\w*", 48.292, 25.935),
    ("Ужгород / Закарпаття", r"ужгород\w*|закарпат\w*", 48.620, 22.287),
    ("Чернігів / Чернігівщина", r"чернігів\w*", 51.498, 31.289),
    ("Ніжин", r"ніжин\w*", 51.045, 31.886),
    ("Прилуки", r"прилук\w*", 50.589, 32.388),
    ("Суми / Сумщина", r"сум\w*", 50.907, 34.798),
    ("Конотоп", r"конотоп\w*", 51.240, 33.202),
    ("Шостка", r"шостк\w*", 51.863, 33.479),
    ("Охтирка", r"охтирк\w*", 50.305, 34.899),
    ("Полтава / Полтавщина", r"полтав\w*", 49.588, 34.551),
    ("Кременчук", r"кременчу\w*", 49.065, 33.410),
    ("Миргород", r"миргород\w*", 49.966, 33.611),
    ("Лубни", r"лубн\w*|лубен\w*", 50.016, 32.998),
    ("Черкаси / Черкащина", r"черкас\w*", 49.444, 32.059),
    ("Умань", r"уман\w*", 48.748, 30.221),
    ("Сміла", r"сміл\w*", 49.222, 31.873),
    ("Кропивницький / Кіровоградщина", r"кропивниц\w*|кіровоград\w*", 48.507, 32.262),
    ("Олександрія", r"олександрі\w*", 48.668, 33.115),
    ("Дніпро / Дніпропетровщина", r"дніпр\w*", 48.464, 35.046),
    ("Кривий Ріг", r"кривий ріг|криворіз\w*", 47.910, 33.391),
    ("Павлоград", r"павлоград\w*", 48.534, 35.870),
    ("Нікополь", r"нікопол\w*", 47.577, 34.396),
    ("Харків / Харківщина", r"харк\w*", 49.993, 36.230),
    ("Чугуїв", r"чугуїв\w*|чугуєв\w*", 49.835, 36.686),
    ("Лозова", r"лозов\w*", 48.889, 36.317),
    ("Запоріжжя", r"запоріж\w*", 47.838, 35.139),
    ("Миколаїв / Миколаївщина", r"миколаїв\w*", 46.975, 31.994),
    ("Вознесенськ", r"вознесенськ\w*", 47.564, 31.335),
    ("Первомайськ", r"первомайськ\w*", 48.044, 30.850),
    ("Одеса / Одещина", r"одес\w*", 46.482, 30.723),
    ("Ізмаїл", r"ізмаїл\w*", 45.350, 28.836),
    ("Чорноморськ", r"чорноморськ\w*", 46.301, 30.656),
    ("Білгород-Дністровський", r"білгород-дністровськ\w*", 46.197, 30.354),
    ("Херсон / Херсонщина", r"херсон\w*", 46.635, 32.616),
]


def extract_heading_and_type(text: str) -> Tuple[int, str]:
    low = text.lower()
    heading = 270
    if re.search(r"північно-захід|північний захід", low):
        heading = 315
    elif re.search(r"північно-схід|північний схід", low):
        heading = 45
    elif re.search(r"південно-захід|південний захід", low):
        heading = 225
    elif re.search(r"південно-схід|південний схід", low):
        heading = 135
    elif re.search(r"\bна північ\b|північн", low):
        heading = 0
    elif re.search(r"\bна схід\b|східн", low):
        heading = 90
    elif re.search(r"\bна південь\b|південн", low):
        heading = 180
    elif re.search(r"\bна захід\b|західн", low):
        heading = 270

    drone_type = "Реактивний БпЛА" if "реактив" in low else "БпЛА Shahed"
    return heading, drone_type


def extract_map_targets(text: str) -> List[Tuple[str, float, float]]:
    low = text.lower()
    found: List[Tuple[str, float, float]] = []
    seen_names: Set[str] = set()
    for name, pattern, lat, lng in UKRAINE_LOCATIONS:
        if re.search(rf"\b{pattern}", low):
            if name not in seen_names:
                seen_names.add(name)
                found.append((name, lat, lng))
    return found


def clean_post_text(
    raw_text: str, strip_links: bool = True, strip_mentions: bool = True
) -> str:
    text = raw_text.strip()
    if strip_links:
        text = re.sub(r"https?://\S+", "", text)
        text = re.sub(r"t\.me/\S+", "", text)
    if strip_mentions:
        text = re.sub(r"@[A-Za-z0-9_]{3,}", "", text)

    promo_line_re = re.compile(
        r"^[\W_]*(?:підписатис\w*|підпишис\w*|подписаться|подпишись|приєднатис\w*|надіслати новину|запропонувати новину)[\W_]*$",
        re.IGNORECASE,
    )
    promo_inline_re = re.compile(
        r"(?:➡️|👉|📲|📢|🔗|✅)?\s*(?:підписатися|підпишись|подписаться|подпишись)\b",
        re.IGNORECASE,
    )

    cleaned_lines: List[str] = []
    empty_streak = 0
    for raw_line in text.splitlines():
        line = promo_inline_re.sub("", raw_line)
        line = re.sub(r"[ \t]{2,}", " ", line).strip()
        if promo_line_re.match(line):
            continue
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
        text=text[:4090],
        parse_mode=parse_mode if parse_mode in ("HTML", "Markdown") else None,
        disable_web_page_preview=True,
    )


async def check_air_alerts(
    session: aiohttp.ClientSession,
    bot,
    settings: Dict[str, Any],
    prev_states: Dict[str, bool],
    initialized: bool,
) -> Tuple[Dict[str, bool], bool]:
    global CURRENT_ALERT_STATES
    if not settings.get("alerts_enabled", True):
        return prev_states, initialized

    region_cfg = settings.get("alert_region", "Вся Україна").strip()
    all_ukraine = region_cfg.lower() in ("", "вся україна", "all", "*")
    wanted_lower = (
        set()
        if all_ukraine
        else {r.strip().lower() for r in region_cfg.split(",") if r.strip()}
    )
    target_channel = settings["target_channel"].strip()

    try:
        async with session.get(
            "https://ubilling.net.ua/aerialalerts/",
            timeout=aiohttp.ClientTimeout(total=10),
        ) as resp:
            if resp.status != 200:
                await db.add_log("WARN", "alert", f"Ubilling API HTTP {resp.status}")
                return prev_states, initialized
            data = await resp.json(content_type=None)

        states = data.get("states", {})
        if not states:
            return prev_states, initialized

        new_states: Dict[str, bool] = {}
        started_regions: List[str] = []
        ended_regions: List[str] = []

        for region_name, info in states.items():
            if not all_ukraine and region_name.lower() not in wanted_lower:
                continue
            is_active = bool(info.get("enabled", False))
            old_active = prev_states.get(region_name)

            if initialized and old_active is not None and is_active != old_active:
                if is_active:
                    started_regions.append(region_name)
                else:
                    ended_regions.append(region_name)

            new_states[region_name] = is_active

        if started_regions:
            joined = ", ".join(started_regions)
            msg = settings.get("alert_start_template", "").replace(
                "{region}", html.escape(joined)
            )
            await publish_text_to_channel(bot, target_channel, msg, "HTML")
            await db.add_log(
                "SUCCESS", "alert", f"Тривога ({joined}) -> {target_channel}"
            )

        if ended_regions:
            joined = ", ".join(ended_regions)
            msg = settings.get("alert_end_template", "").replace(
                "{region}", html.escape(joined)
            )
            await publish_text_to_channel(bot, target_channel, msg, "HTML")
            await db.add_log(
                "SUCCESS", "alert", f"Відбій ({joined}) -> {target_channel}"
            )

        if not initialized:
            active_cnt = sum(1 for v in new_states.values() if v)
            await db.add_log(
                "INFO",
                "alert",
                f"Моніторинг тривог запущено ({len(new_states)} областей, зараз тривога в {active_cnt})",
            )

        CURRENT_ALERT_STATES = dict(new_states)
        return new_states, True
    except Exception as exc:
        await db.add_log("WARN", "alert", f"Помилка перевірки тривог: {exc}")
        return prev_states, initialized


async def _collect_matching_posts(
    settings: Dict[str, Any],
    username: str,
    posts: List[Tuple[int, str]],
) -> List[str]:
    collected: List[str] = []
    ttl_min = int(settings.get("map_ttl_minutes", 25))

    for _post_id, raw_text in posts:
        cleaned = clean_post_text(
            raw_text,
            strip_links=settings["strip_links"],
            strip_mentions=settings["strip_mentions"],
        )
        if not cleaned:
            continue

        matched, _reason = matches_filters(
            cleaned, settings["keywords"], settings["stop_words"]
        )
        if not matched:
            continue

        msg_hash = hashlib.sha256(cleaned.encode("utf-8")).hexdigest()
        if await db.is_hash_posted(msg_hash):
            continue

        await db.mark_hash_posted(msg_hash, f"@{username}", cleaned)
        heading, drone_type = extract_heading_and_type(cleaned)
        for loc_name, lat, lng in extract_map_targets(cleaned):
            await db.add_map_target(
                loc_name,
                lat,
                lng,
                cleaned,
                f"@{username}",
                ttl_min,
                heading=heading,
                drone_type=drone_type,
            )
        collected.append(cleaned)

    return collected


async def _publish_batch(
    bot, settings: Dict[str, Any], items: List[str], label: str
) -> int:
    if not items:
        return 0
    target_channel = settings["target_channel"].strip()
    parse_mode = settings["parse_mode"]

    if len(items) == 1:
        combined_body = items[0]
    else:
        combined_body = "\n\n".join(f"• {item}" for item in items)

    formatted = format_channel_post(
        combined_body,
        settings["post_prefix"],
        settings["post_suffix"],
        parse_mode,
    )
    await publish_text_to_channel(bot, target_channel, formatted, parse_mode)
    await db.add_log(
        "SUCCESS",
        "publish",
        f"Опубліковано 1 зведеним постом ({len(items)} подій, {label}) -> {target_channel}",
    )
    return len(items)


async def scan_recent_posts(get_bot_fn, count: int = 3) -> int:
    settings = await db.get_all_settings()
    bot = get_bot_fn()
    target_channel = settings.get("target_channel", "").strip()
    if not bot or not target_channel:
        raise RuntimeError("Не підключено бота або не вказано TARGET_CHANNEL")

    sources = [s for s in await db.list_sources() if s["is_active"]]
    batch_items: List[str] = []
    used_sources: List[str] = []

    async with aiohttp.ClientSession() as session:
        for src in sources:
            username = src["channel_username"]
            posts = await fetch_public_channel_posts(session, username)
            if not posts:
                continue
            await db.update_source_last_post(src["id"], posts[-1][0])
            matched = await _collect_matching_posts(
                settings, username, posts[-count:]
            )
            if matched:
                batch_items.extend(matched)
                used_sources.append(f"@{username}")

    return await _publish_batch(
        bot, settings, batch_items, ", ".join(used_sources) or "ручне сканування"
    )


async def monitor_loop(get_bot_fn, stop_event: asyncio.Event) -> None:
    await db.add_log("INFO", "monitor", "Фоновий цикл моніторингу запущено")
    prev_alert_states: Dict[str, bool] = {}
    alerts_initialized = False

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

                prev_alert_states, alerts_initialized = await check_air_alerts(
                    session, bot, settings, prev_alert_states, alerts_initialized
                )

                sources = await db.list_sources()
                active_sources = [s for s in sources if s["is_active"]]

                batch_items: List[str] = []
                used_sources: List[str] = []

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
                            matched = await _collect_matching_posts(
                                settings, username, posts[-1:]
                            )
                            if matched:
                                batch_items.extend(matched)
                                used_sources.append(f"@{username}")
                            await db.add_log(
                                "INFO",
                                "monitor",
                                f"Ініціалізовано @{username}, останній пост #{newest_id}",
                            )
                            continue

                        new_posts = [p for p in posts if p[0] > last_id]
                        if new_posts:
                            await db.update_source_last_post(src["id"], new_posts[-1][0])
                            matched = await _collect_matching_posts(
                                settings, username, new_posts
                            )
                            if matched:
                                batch_items.extend(matched)
                                used_sources.append(f"@{username}")
                    except Exception as exc:
                        await db.add_log(
                            "WARN",
                            "monitor",
                            f"Помилка читання @{username}: {exc}",
                        )

                if batch_items:
                    await _publish_batch(
                        bot, settings, batch_items, ", ".join(used_sources)
                    )

                try:
                    await asyncio.wait_for(stop_event.wait(), timeout=interval)
                except asyncio.TimeoutError:
                    pass
            except Exception as exc:
                await db.add_log("ERROR", "monitor", f"Збій циклу моніторингу: {exc}")
                await asyncio.sleep(5)
