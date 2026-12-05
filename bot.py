import base64
import json
import logging
import os
import re
from datetime import datetime, timezone

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ChatMemberStatus
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

TOKEN = os.environ["BOT_TOKEN"]
BASE_URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
PORT = int(os.environ.get("PORT", "10000"))
STATE_MARKER = "MAFIA_TOURNAMENT_STATE_V1:"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s: %(message)s",
)
log = logging.getLogger(__name__)
logging.getLogger("httpx").setLevel(logging.WARNING)


def default_state():
    return {"active": False, "wins": {}, "seen": []}


def storage_text(state):
    payload = json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii")
    return (
        "🏆 Mafia Tournament Bot — ma’lumot saqlash xabari. "
        "Iltimos, o‘chirmang va pin’dan chiqarmang.\n"
        f"<tg-spoiler>{STATE_MARKER}{encoded}</tg-spoiler>"
    )


def read_storage(message):
    if not message or not message.text:
        return None
    for line in message.text.splitlines():
        if line.startswith(STATE_MARKER):
            try:
                raw = base64.urlsafe_b64decode(line[len(STATE_MARKER):].encode("ascii"))
                value = json.loads(raw.decode("utf-8"))
                if isinstance(value, dict) and "active" in value and "wins" in value:
                    value.setdefault("seen", [])
                    return value
            except Exception:
                log.exception("Could not read the pinned tournament state")
                return None
    return None


async def load_state(chat_id, context):
    chat = await context.bot.get_chat(chat_id)
    pinned = chat.pinned_message
    return read_storage(pinned), pinned


async def save_state(chat_id, context, state, pinned=None):
    if pinned and read_storage(pinned) is not None:
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=pinned.message_id,
            text=storage_text(state),
            parse_mode="HTML",
        )
        return pinned

    sent = await context.bot.send_message(
        chat_id=chat_id,
        text=storage_text(state),
        parse_mode="HTML",
    )
    await context.bot.pin_chat_message(
        chat_id=chat_id,
        message_id=sent.message_id,
        disable_notification=True,
    )
    return sent


async def is_owner(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    user, chat = update.effective_user, update.effective_chat
    if not user or not chat:
        return False
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
        return member.status == ChatMemberStatus.OWNER
    except Exception:
        log.exception("Owner verification failed")
        return False


async def start_tournament(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    message = update.effective_message
    if not chat or chat.type not in ("group", "supergroup"):
        await message.reply_text("Bu buyruq guruh ichida ishlaydi.")
        return
    if not await is_owner(update, context):
        await message.reply_text("Faqat guruh egasi turnirni boshlashi mumkin.")
        return

    try:
        state, pinned = await load_state(chat.id, context)
        if state and state.get("active"):
            await message.reply_text("Bu guruhda turnir allaqachon davom etmoqda.")
            return
        state = {"active": True, "wins": {}, "seen": [],
                 "started_at": datetime.now(timezone.utc).isoformat()}
        await save_state(chat.id, context, state, pinned)
    except Exception:
        log.exception("Could not create or pin tournament storage")
        await message.reply_text(
            "Saqlash xabarini pin qila olmadim. Botni guruhga administrator qiling "
            "va xabarlarni pin qilish huquqini bering, keyin qayta urinib ko‘ring."
        )
        return

    await message.reply_text("🏆 Turnir boshlandi! O‘yin natijalari hisobga olinadi.")


async def end_tournament(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    message = update.effective_message
    if not chat or chat.type not in ("group", "supergroup"):
        await message.reply_text("Bu buyruq guruh ichida ishlaydi.")
        return
    if not await is_owner(update, context):
        await message.reply_text("Faqat guruh egasi turnirni yakunlashi mumkin.")
        return

    state, _ = await load_state(chat.id, context)
    if not state or not state.get("active"):
        await message.reply_text("Bu guruhda faol turnir yo‘q.")
        return

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton(
            "✅ Ha, yakunlash",
            callback_data=f"finish:{chat.id}:{update.effective_user.id}",
        ),
        InlineKeyboardButton(
            "❌ Bekor qilish",
            callback_data=f"cancel:{chat.id}:{update.effective_user.id}",
        ),
    ]])
    await message.reply_text(
        "Turnirni yakunlashni tasdiqlaysiz?", reply_markup=keyboard
    )


async def finish_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    try:
        action, chat_text, owner_text = query.data.split(":")
        chat_id, owner_id = int(chat_text), int(owner_text)
    except Exception:
        await query.edit_message_text("So‘rov yaroqsiz.")
        return

    if query.from_user.id != owner_id or query.message.chat_id != chat_id:
        await query.answer(
            "Bu tasdiq faqat buyruq bergan guruh egasi uchun.", show_alert=True
        )
        return
    if action == "cancel":
        await query.edit_message_text("Turnirni yakunlash bekor qilindi.")
        return

    state, pinned = await load_state(chat_id, context)
    if not state or not state.get("active"):
        await query.edit_message_text(
            "Turnir holati topilmadi. Saqlash xabari pin qilinganini tekshiring."
        )
        return

    rows = sorted(
        state.get("wins", {}).values(),
        key=lambda row: (-int(row["wins"]), row["name"].casefold()),
    )
    state["active"] = False
    await save_state(chat_id, context, state, pinned)

    if not rows:
        result = "Turnir yakunlandi. Hisoblangan g‘alabalar yo‘q."
    else:
        top_score = int(rows[0]["wins"])
        champions = [row["name"] for row in rows if int(row["wins"]) == top_score]
        lines = ["🏆 TURNIR YAKUNLANDI", "", "📊 Yakuniy jadval:"]
        lines.extend(
            f"{index}. {row['name']} — {row['wins']} ta g‘alaba"
            for index, row in enumerate(rows, 1)
        )
        lines.extend([
            "",
            "👑 Chempion" + ("lar" if len(champions) > 1 else "")
            + ": " + ", ".join(champions),
        ])
        result = "\n".join(lines)

    await query.edit_message_text(result)


def extract_winners(message_text: str):
    if not re.search(
        r"o['‘’]?yin\s+tugadi|игра\s+окончена|game\s+over",
        message_text,
        re.I,
    ):
        return []

    section = re.search(
        r"(?:g['‘’]?oliblar|г[оo]либлар|победител[ьи])\s*:\s*"
        r"(.*?)(?=\n\s*(?:qolgan\s+o['‘’]?yinchilar|остал[ьи]с[ья]|"
        r"remaining\s+players)\s*:|\Z)",
        message_text,
        re.I | re.S,
    )
    if not section:
        return []

    winners = []
    for raw_line in section.group(1).splitlines():
        match = re.match(r"^(.+?)\s+[-–—]\s+.+$", raw_line.strip())
        if not match:
            continue
        name = match.group(1).strip().strip("•*- ")
        if (
            name
            and name.casefold() not in {"no one", "никто", "hech kim"}
            and name.casefold() not in {item.casefold() for item in winners}
        ):
            winners.append(name)
    return winners


async def watch_results(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    chat = update.effective_chat
    if not message or not chat or chat.type not in ("group", "supergroup"):
        return

    message_text = message.text or message.caption or ""
    winners = extract_winners(message_text)
    if not winners:
        return

    state, pinned = await load_state(chat.id, context)
    if not state or not state.get("active"):
        return

    seen = state.setdefault("seen", [])
    if message.message_id in seen:
        return

    wins = state.setdefault("wins", {})
    for name in winners:
        key = name.casefold()
        if key in wins:
            wins[key]["wins"] = int(wins[key]["wins"]) + 1
            wins[key]["name"] = name
        else:
            wins[key] = {"name": name, "wins": 1}

    seen.append(message.message_id)
    state["seen"] = seen[-3000:]
    await save_state(chat.id, context, state, pinned)
    log.info("Counted winners in %s: %s", chat.id, winners)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "Mafia turnir statistikasi bot.\n"
        "Muallif: Mirdiyor Mirkamolov\n\n"
        "#startturnir — turnirni boshlash (guruh egasi)\n"
        "#endturnir — turnirni yakunlash (guruh egasi)\n\n"
        "Bot o‘yin natijasidagi «G'oliblar:» bo‘limini sanaydi. "
        "BotFather’da /setprivacy → Disable qiling. "
        "Botni administrator qilib, xabarlarni pin qilish huquqini bering. "
        "Turnir hisobi guruhdagi pin qilingan yashirin saqlash xabarida turadi: "
        "uni o‘chirmang va pin’dan chiqarmang."
    )


def main():
    if not BASE_URL:
        raise RuntimeError(
            "RENDER_EXTERNAL_URL is missing; deploy this bot as a Render Web Service."
        )

    application = Application.builder().token(TOKEN).build()
    application.add_handler(CommandHandler("start", help_command))
    application.add_handler(
        MessageHandler(filters.Regex(r"(?i)#startturnir\b"), start_tournament)
    )
    application.add_handler(
        MessageHandler(filters.Regex(r"(?i)#endturnir\b"), end_tournament)
    )
    application.add_handler(
        CallbackQueryHandler(finish_callback, pattern=r"^(finish|cancel):")
    )
    application.add_handler(
        MessageHandler(filters.TEXT | filters.CAPTION, watch_results)
    )

    webhook_path = TOKEN.replace(":", "_")
    log.info("Starting Telegram webhook service")
    application.run_webhook(
        listen="0.0.0.0",
        port=PORT,
        url_path=webhook_path,
        webhook_url=f"{BASE_URL}/{webhook_path}",
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=False,
    )


if __name__ == "__main__":
    main()
