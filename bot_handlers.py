from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

import database as db
from monitor import format_channel_post, publish_text_to_channel

router = Router()


class ManualPostState(StatesGroup):
    waiting_for_text = State()


def build_dm_keyboard(monitoring_enabled: bool) -> InlineKeyboardMarkup:
    toggle_text = (
        "⏸ Призупинити моніторинг" if monitoring_enabled else "▶️ Увімкнути моніторинг"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=toggle_text, callback_data="dm:toggle_mon")],
            [
                InlineKeyboardButton(
                    text="📝 Надіслати пост у ТГК", callback_data="dm:manual_post"
                )
            ],
            [
                InlineKeyboardButton(text="📊 Статистика", callback_data="dm:stats"),
                InlineKeyboardButton(text="🛰 Останні пости", callback_data="dm:recent"),
            ],
        ]
    )


async def check_dm_access(user_id: int, username: str = "") -> bool:
    user = await db.is_user_allowed(user_id)
    if user:
        return True
    await db.add_log(
        "WARN",
        "auth",
        f"Відхилено доступ у ЛС для TG ID {user_id} (@{username or 'unknown'})",
    )
    return False


@router.message(CommandStart(), F.chat.type == "private")
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    uid = message.from_user.id
    if not await check_dm_access(uid, message.from_user.username or ""):
        await message.answer(
            f"⛔ <b>Доступ заборонено.</b>\n\nВаш Telegram ID: <code>{uid}</code>\n"
            "Додайте цей ID у веб-панелі керування, щоб отримати доступ до бота в ЛС.",
            parse_mode="HTML",
        )
        return

    settings = await db.get_all_settings()
    status = "🟢 Активний" if settings["monitoring_enabled"] else "🔴 На паузі"
    await message.answer(
        f"🛰 <b>Панель керування ботом (ЛС)</b>\n\n"
        f"• Статус моніторингу: <b>{status}</b>\n"
        f"• Цільовий ТГК: <code>{settings['target_channel'] or 'не задано'}</code>\n"
        f"• Ваш ID: <code>{uid}</code>",
        parse_mode="HTML",
        reply_markup=build_dm_keyboard(settings["monitoring_enabled"]),
    )


@router.callback_query(F.data == "dm:toggle_mon")
async def cb_toggle_monitoring(callback: CallbackQuery) -> None:
    uid = callback.from_user.id
    if not await check_dm_access(uid, callback.from_user.username or ""):
        await callback.answer("⛔ Немає доступу", show_alert=True)
        return

    settings = await db.get_all_settings()
    new_val = not settings["monitoring_enabled"]
    await db.update_settings({"monitoring_enabled": new_val})
    await db.add_log(
        "INFO",
        "dm_control",
        f"Користувач {uid} змінив статус моніторингу на {'ON' if new_val else 'OFF'}",
    )
    status = "🟢 Активний" if new_val else "🔴 На паузі"
    await callback.message.edit_text(
        f"🛰 <b>Панель керування ботом (ЛС)</b>\n\n"
        f"• Статус моніторингу: <b>{status}</b>\n"
        f"• Цільовий ТГК: <code>{settings['target_channel'] or 'не задано'}</code>\n"
        f"• Ваш ID: <code>{uid}</code>",
        parse_mode="HTML",
        reply_markup=build_dm_keyboard(new_val),
    )
    await callback.answer("Статус оновлено!")


@router.callback_query(F.data == "dm:stats")
async def cb_stats(callback: CallbackQuery) -> None:
    uid = callback.from_user.id
    if not await check_dm_access(uid, callback.from_user.username or ""):
        await callback.answer("⛔ Немає доступу", show_alert=True)
        return
    stats = await db.get_stats()
    settings = await db.get_all_settings()
    await callback.message.answer(
        f"📊 <b>Статистика системи</b>\n\n"
        f"• Опубліковано постів: <b>{stats['total_posts']}</b>\n"
        f"• Активних джерел: <b>{stats['active_sources']}</b>\n"
        f"• Дозволених адмінів у ЛС: <b>{stats['active_admins']}</b>\n"
        f"• Інтервал опитування: <b>{settings['poll_interval']} сек</b>",
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data == "dm:recent")
async def cb_recent(callback: CallbackQuery) -> None:
    uid = callback.from_user.id
    if not await check_dm_access(uid, callback.from_user.username or ""):
        await callback.answer("⛔ Немає доступу", show_alert=True)
        return
    posts = await db.get_recent_posts(5)
    if not posts:
        await callback.message.answer("Поки що немає опублікованих сповіщень.")
    else:
        lines = ["🛰 <b>Останні 5 публікацій:</b>\n"]
        for p in posts:
            lines.append(f"• <i>{p['created_at']}</i> ({p['source']}):\n{p['preview'][:120]}...\n")
        await callback.message.answer("\n".join(lines), parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data == "dm:manual_post")
async def cb_manual_post(callback: CallbackQuery, state: FSMContext) -> None:
    uid = callback.from_user.id
    if not await check_dm_access(uid, callback.from_user.username or ""):
        await callback.answer("⛔ Немає доступу", show_alert=True)
        return
    await state.set_state(ManualPostState.waiting_for_text)
    await callback.message.answer(
        "✍️ Надішліть текст повідомлення, яке бот має опублікувати у ваш ТГК (без пересилання).\n"
        "Для скасування надішліть /start."
    )
    await callback.answer()


@router.message(ManualPostState.waiting_for_text, F.chat.type == "private")
async def handle_manual_post_text(message: Message, state: FSMContext) -> None:
    uid = message.from_user.id
    if not await check_dm_access(uid, message.from_user.username or ""):
        await state.clear()
        return

    text = (message.text or "").strip()
    if not text:
        await message.answer("Надішліть текстове повідомлення.")
        return

    settings = await db.get_all_settings()
    formatted = format_channel_post(
        text, settings["post_prefix"], settings["post_suffix"], settings["parse_mode"]
    )
    try:
        await publish_text_to_channel(
            message.bot, settings["target_channel"], formatted, settings["parse_mode"]
        )
        await db.add_log(
            "SUCCESS", "dm_control", f"Користувач {uid} опублікував пост у ТГК вручну"
        )
        await message.answer("✅ Повідомлення успішно опубліковано в ТГК!")
    except Exception as exc:
        await db.add_log("ERROR", "dm_control", f"Помилка ручної публікації: {exc}")
        await message.answer(f"❌ Помилка публікації: {exc}")
    await state.clear()


@router.message(F.chat.type == "private")
async def fallback_private_message(message: Message) -> None:
    uid = message.from_user.id
    if not await check_dm_access(uid, message.from_user.username or ""):
        await message.answer(
            f"⛔ Немає доступу. Ваш ID: <code>{uid}</code>", parse_mode="HTML"
        )
        return
    settings = await db.get_all_settings()
    await message.answer(
        "Оберіть дію з меню нижче:",
        reply_markup=build_dm_keyboard(settings["monitoring_enabled"]),
    )
