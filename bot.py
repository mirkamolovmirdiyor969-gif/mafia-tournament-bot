import logging
import os
import re
from datetime import datetime, timezone

import psycopg
from psycopg.rows import dict_row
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
DATABASE_URL = os.environ["DATABASE_URL"]
BASE_URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
PORT = int(os.environ.get("PORT", "10000"))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s: %(message)s",
)
log = logging.getLogger(__name__)


def db():
    return psycopg.connect(DATABASE_URL, row_factory=dict_row)


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS tournaments (
                chat_id BIGINT PRIMARY KEY,
                chat_title TEXT NOT NULL,
                started_at TEXT NOT NULL
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS wins (
                chat_id BIGINT NOT NULL,
                player_key TEXT NOT NULL,
                player_name TEXT NOT NULL,
                wins INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (chat_id, player_key)
            )
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS seen_messages (
                chat_id BIGINT NOT NULL,
                message_id BIGINT NOT NULL,
                PRIMARY KEY (chat_id, message_id)
            )
        """)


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
    if not chat or chat.type not in ("group", "supergroup"):
        await update.effective_message.reply_text("Bu buyruq guruh ichida ishlaydi.")
        return
    if not await is_owner(update, context):
        await update.effective_message.reply_text(
            "Faqat guruh egasi turnirni boshlashi mumkin."
        )
        return

    with db() as con:
        active = con.execute(
            "SELECT 1 FROM tournaments WHERE chat_id=%s", (chat.id,)
        ).fetchone()
        if active:
            await update.effective_message.reply_text(
                "Bu guruhda turnir allaqachon davom etmoqda."
            )
            return
        con.execute("DELETE FROM wins WHERE chat_id=%s", (chat.id,))
        con.execute("DELETE FROM seen_messages WHERE chat_id=%s", (chat.id,))
        con.execute(
            "INSERT INTO tournaments (chat_id, chat_title, started_at) VALUES (%s,%s,%s)",
            (chat.id, chat.title or "Guruh", datetime.now(timezone.utc).isoformat()),
        )

    await update.effective_message.reply_text(
        "🏆 Turnir boshlandi! O‘yin natijalari hisobga olinadi."
    )


async def end_tournament(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or chat.type not in ("group", "supergroup"):
        await update.effective_message.reply_text("Bu buyruq guruh ichida ishlaydi.")
        return
    if not await is_owner(update, context):
        await update.effective_message.reply_text(
            "Faqat guruh egasi turnirni yakunlashi mumkin."
        )
        return

    with db() as con:
        active = con.execute(
            "SELECT 1 FROM tournaments WHERE chat_id=%s", (chat.id,)
        ).fetchone()
    if not active:
        await update.effective_message.reply_text("Bu guruhda faol turnir yo‘q.")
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
    await update.effective_message.reply_text(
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

    with db() as con:
        rows = con.execute(
            """
            SELECT player_name, wins
            FROM wins
            WHERE chat_id=%s
            ORDER BY wins DESC, lower(player_name)
            """,
            (chat_id,),
        ).fetchall()
        con.execute("DELETE FROM tournaments WHERE chat_id=%s", (chat_id,))

    if not rows:
        result = "Turnir yakunlandi. Hisoblangan g‘alabalar yo‘q."
    else:
        top_score = rows[0]["wins"]
        champions = [row["player_name"] for row in rows if row["wins"] == top_score]
        lines = ["🏆 TURNIR YAKUNLANDI", "", "📊 Yakuniy jadval:"]
        lines.extend(
            f"{index}. {row['player_name']} — {row['wins']} ta g‘alaba"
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
        if name and name.casefold() not in {
            "no one", "никто", "hech kim"
        } and name.casefold() not in {item.casefold() for item in winners}:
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

    with db() as con:
        active = con.execute(
            "SELECT 1 FROM tournaments WHERE chat_id=%s", (chat.id,)
        ).fetchone()
        if not active:
            return

        inserted = con.execute(
            """
            INSERT INTO seen_messages (chat_id, message_id)
            VALUES (%s, %s)
            ON CONFLICT (chat_id, message_id) DO NOTHING
            RETURNING message_id
            """,
            (chat.id, message.message_id),
        ).fetchone()
        if not inserted:
            return

        for name in winners:
            con.execute(
                """
                INSERT INTO wins (chat_id, player_key, player_name, wins)
                VALUES (%s, %s, %s, 1)
                ON CONFLICT (chat_id, player_key)
                DO UPDATE SET wins = wins.wins + 1, player_name = EXCLUDED.player_name
                """,
                (chat.id, name.casefold(), name),
            )

    log.info("Counted winners in %s: %s", chat.id, winners)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "Mafia turnir statistikasi bot.\n\n"
        "#startturnir — turnirni boshlash (guruh egasi)\n"
        "#endturnir — turnirni yakunlash (guruh egasi)\n\n"
        "Bot o‘yin natijasidagi «G'oliblar:» bo‘limini sanaydi. "
        "Xabarlarni ko‘rishi uchun BotFather’da /setprivacy → Disable qiling "
        "yoki botni guruhga admin qiling."
    )


def main():
    if not BASE_URL:
        raise RuntimeError("RENDER_EXTERNAL_URL is missing; deploy this bot as a Render Web Service.")

    init_db()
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
