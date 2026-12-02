import os
import re
import sqlite3
import logging
from datetime import datetime, timezone

from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ChatMemberStatus
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, ContextTypes, filters

TOKEN = os.environ["BOT_TOKEN"]
DB_PATH = os.getenv("DB_PATH", "mafia_tournament.sqlite3")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")
log = logging.getLogger(__name__)


def db():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    return con


def init_db():
    with db() as con:
        con.execute("""CREATE TABLE IF NOT EXISTS tournaments (
            chat_id INTEGER PRIMARY KEY, chat_title TEXT NOT NULL, started_at TEXT NOT NULL)""")
        con.execute("""CREATE TABLE IF NOT EXISTS wins (
            chat_id INTEGER NOT NULL, player_name TEXT NOT NULL COLLATE NOCASE,
            wins INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(chat_id, player_name))""")
        con.execute("""CREATE TABLE IF NOT EXISTS seen_messages (
            chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL,
            PRIMARY KEY(chat_id, message_id))""")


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
        await update.effective_message.reply_text("Faqat guruh egasi turnirni boshlashi mumkin.")
        return
    with db() as con:
        if con.execute("SELECT 1 FROM tournaments WHERE chat_id=?", (chat.id,)).fetchone():
            await update.effective_message.reply_text("Bu guruhda turnir allaqachon davom etmoqda.")
            return
        con.execute("DELETE FROM wins WHERE chat_id=?", (chat.id,))
        con.execute("DELETE FROM seen_messages WHERE chat_id=?", (chat.id,))
        con.execute("INSERT INTO tournaments VALUES(?,?,?)",
                    (chat.id, chat.title or "Guruh", datetime.now(timezone.utc).isoformat()))
    await update.effective_message.reply_text("🏆 Turnir boshlandi! O‘yin natijalari hisobga olinadi.")


async def end_tournament(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or chat.type not in ("group", "supergroup"):
        await update.effective_message.reply_text("Bu buyruq guruh ichida ishlaydi.")
        return
    if not await is_owner(update, context):
        await update.effective_message.reply_text("Faqat guruh egasi turnirni yakunlashi mumkin.")
        return
    with db() as con:
        active = con.execute("SELECT 1 FROM tournaments WHERE chat_id=?", (chat.id,)).fetchone()
    if not active:
        await update.effective_message.reply_text("Bu guruhda faol turnir yo‘q.")
        return
    kb = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Ha, yakunlash", callback_data=f"finish:{chat.id}:{update.effective_user.id}"),
        InlineKeyboardButton("❌ Bekor qilish", callback_data=f"cancel:{chat.id}:{update.effective_user.id}")
    ]])
    await update.effective_message.reply_text("Turnirni yakunlashni tasdiqlaysizmi?", reply_markup=kb)


async def finish_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    try:
        action, chat_text, owner_text = q.data.split(":")
        chat_id, owner_id = int(chat_text), int(owner_text)
    except Exception:
        await q.edit_message_text("So‘rov yaroqsiz.")
        return
    if q.from_user.id != owner_id or q.message.chat_id != chat_id:
        await q.answer("Bu tasdiq faqat buyruq bergan guruh egasi uchun.", show_alert=True)
        return
    if action == "cancel":
        await q.edit_message_text("Turnirni yakunlash bekor qilindi.")
        return
    with db() as con:
        rows = con.execute("SELECT player_name, wins FROM wins WHERE chat_id=? ORDER BY wins DESC, player_name COLLATE NOCASE",
                           (chat_id,)).fetchall()
        con.execute("DELETE FROM tournaments WHERE chat_id=?", (chat_id,))
    if not rows:
        result = "Turnir yakunlandi. Hisoblangan g‘alabalar yo‘q."
    else:
        top = rows[0]["wins"]
        champs = [r["player_name"] for r in rows if r["wins"] == top]
        lines = ["🏆 TURNIR YAKUNLANDI", "", "📊 Yakuniy jadval:"]
        lines += [f"{i}. {r['player_name']} — {r['wins']} ta g‘alaba" for i, r in enumerate(rows, 1)]
        lines += ["", "👑 Chempion" + ("lar" if len(champs) > 1 else "") + ": " + ", ".join(champs)]
        result = "\n".join(lines)
    await q.edit_message_text(result)


def extract_winners(text: str):
    if not re.search(r"o['‘’]?yin\s+tugadi|игра\s+окончена|game\s+over", text, re.I):
        return []
    section = re.search(
        r"(?:g['‘’]?oliblar|г[оo]либлар|победител[ьи])\s*:\s*(.*?)(?=\n\s*(?:qolgan\s+o['‘’]?yinchilar|остал[ьи]с[ья]|remaining\s+players)\s*:|\Z)",
        text, re.I | re.S)
    if not section:
        return []
    winners = []
    for raw in section.group(1).splitlines():
        m = re.match(r"^(.+?)\s+[-–—]\s+.+$", raw.strip())
        if not m:
            continue
        name = m.group(1).strip().strip("•*- ")
        if name and name.lower() not in {"no one", "никто", "hech kim"} and name not in winners:
            winners.append(name)
    return winners


async def watch_results(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type not in ("group", "supergroup"):
        return
    text = msg.text or msg.caption or ""
    winners = extract_winners(text)
    if not winners:
        return
    with db() as con:
        if not con.execute("SELECT 1 FROM tournaments WHERE chat_id=?", (chat.id,)).fetchone():
            return
        try:
            con.execute("INSERT INTO seen_messages VALUES(?,?)", (chat.id, msg.message_id))
        except sqlite3.IntegrityError:
            return
        for name in winners:
            con.execute("""INSERT INTO wins VALUES(?,?,1)
                ON CONFLICT(chat_id, player_name) DO UPDATE SET wins=wins+1""", (chat.id, name))
    log.info("Counted winners in %s: %s", chat.id, winners)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "Mafia turnir statistikasi bot.\n\n"
        "#startturnir — turnirni boshlash (guruh egasi)\n"
        "#endturnir — turnirni yakunlash (guruh egasi)\n\n"
        "Bot o‘yin natijasidagi «G'oliblar:» bo‘limini sanaydi. "
        "Xabarlarni ko‘rishi uchun BotFather’da /setprivacy → Disable qiling yoki botni guruhga admin qiling."
    )


def main():
    init_db()
    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("start", help_command))
    app.add_handler(MessageHandler(filters.Regex(r"(?i)#startturnir\b"), start_tournament))
    app.add_handler(MessageHandler(filters.Regex(r"(?i)#endturnir\b"), end_tournament))
    app.add_handler(CallbackQueryHandler(finish_callback, pattern=r"^(finish|cancel):"))
    app.add_handler(MessageHandler(filters.TEXT | filters.CAPTION, watch_results))
    log.info("Bot is starting")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
