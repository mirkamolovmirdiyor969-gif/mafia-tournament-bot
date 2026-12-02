"""
Mafia Tournament Bot — v1
- Each Telegram group's creator is that group's Owner.
- #startturnir starts a separate tournament for that group.
- #endturnir asks that group's Owner to confirm ending it.
- Completed Mafia result messages are parsed and winner counts are stored in SQLite.

Requires:
    pip install python-telegram-bot==21.10

Before running:
    1. Create a bot with @BotFather and copy its token.
    2. In @BotFather, run /setprivacy -> select your bot -> Disable.
       (Alternatively, make the bot an administrator in each group.)
    3. Set BOT_TOKEN in your environment.
    4. Run: python mafia_tournament_bot.py
"""

import logging
import os
import re
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatMemberStatus
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

DB_PATH = os.getenv("DB_PATH", "mafia_tournament.sqlite3")
BOT_TOKEN = os.getenv("BOT_TOKEN")

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
log = logging.getLogger("mafia-tournament")


def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    with db() as con:
        con.execute("""
            CREATE TABLE IF NOT EXISTS tournaments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                started_by INTEGER NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,
                active INTEGER NOT NULL DEFAULT 1
            )
        """)
        con.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS one_active_tournament_per_group
            ON tournaments(chat_id) WHERE active = 1
        """)
        con.execute("""
            CREATE TABLE IF NOT EXISTS results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tournament_id INTEGER NOT NULL,
                chat_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                winner_name TEXT NOT NULL,
                recorded_at TEXT NOT NULL,
                UNIQUE(chat_id, message_id, winner_name),
                FOREIGN KEY(tournament_id) REFERENCES tournaments(id)
            )
        """)


async def is_group_owner(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if not update.effective_chat or not update.effective_user:
        return False
    try:
        member = await context.bot.get_chat_member(
            update.effective_chat.id, update.effective_user.id
        )
        return member.status == ChatMemberStatus.CREATOR
    except Exception:
        log.exception("Could not verify group owner")
        return False


def active_tournament(chat_id: int):
    with db() as con:
        return con.execute(
            "SELECT * FROM tournaments WHERE chat_id=? AND active=1",
            (chat_id,),
        ).fetchone()


def parse_winners(message: str):
    """
    Reads messages shaped like:
      G'oliblar:
      Name - 🤵 Don

      Qolgan o'yinchilar:
      ...
    Returns names listed only in the winners section.
    """
    normalized = message.replace("\r\n", "\n")
    lines = normalized.splitlines()

    winner_heading = re.compile(r"^\s*(?:g['‘’ʻ]?oliblar|winners)\s*:\s*$", re.I)
    other_heading = re.compile(
        r"^\s*(?:qolgan\s+o['‘’ʻ]?yinchilar|remaining\s+players)\s*:\s*$",
        re.I,
    )

    in_winners = False
    names = []
    for line in lines:
        if winner_heading.match(line):
            in_winners = True
            continue
        if in_winners and other_heading.match(line):
            break
        if not in_winners:
            continue

        # Player rows usually look like: nickname - role
        if " - " in line:
            name = line.split(" - ", 1)[0].strip()
            if name and name.lower() not in {"no one", "none", "yo‘q", "yoq"}:
                names.append(name)

    # Keep order, remove duplicates within one result.
    return list(dict.fromkeys(names))


async def start_tournament(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or chat.type == "private":
        return
    if not await is_group_owner(update, context):
        await update.effective_message.reply_text(
            "⛔ Bu buyruqni faqat guruh Owner'i ishlata oladi."
        )
        return

    if active_tournament(chat.id):
        await update.effective_message.reply_text(
            "⚠️ Bu guruhda turnir allaqachon faol."
        )
        return

    with db() as con:
        con.execute(
            "INSERT INTO tournaments(chat_id, started_by, started_at, active) "
            "VALUES (?, ?, ?, 1)",
            (
                chat.id,
                update.effective_user.id,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
    await update.effective_message.reply_text(
        "🏆 Mafia turniri boshlandi!\n"
        "O‘yin natijalari avtomatik hisoblanadi.\n"
        "Turnirni tugatish uchun #endturnir yozing."
    )


async def request_end(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or chat.type == "private":
        return
    if not await is_group_owner(update, context):
        await update.effective_message.reply_text(
            "⛔ Bu buyruqni faqat guruh Owner'i ishlata oladi."
        )
        return

    tournament = active_tournament(chat.id)
    if not tournament:
        await update.effective_message.reply_text("ℹ️ Hozir faol turnir yo‘q.")
        return

    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Ha, yakunlash", callback_data=f"end:{tournament['id']}"),
        InlineKeyboardButton("Bekor qilish", callback_data=f"cancel:{tournament['id']}"),
    ]])
    await update.effective_message.reply_text(
        "Turnirni yakunlashni tasdiqlaysizmi?",
        reply_markup=keyboard,
    )


async def end_confirmation(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    action, raw_id = query.data.split(":", 1)
    tournament_id = int(raw_id)

    chat_id = query.message.chat_id
    try:
        member = await context.bot.get_chat_member(chat_id, query.from_user.id)
        is_owner = member.status == ChatMemberStatus.CREATOR
    except Exception:
        is_owner = False

    if not is_owner:
        await query.answer("Faqat guruh Owner'i tasdiqlashi mumkin.", show_alert=True)
        return

    tournament = active_tournament(chat_id)
    if not tournament or tournament["id"] != tournament_id:
        await query.edit_message_text("Bu turnir endi faol emas.")
        return

    if action == "cancel":
        await query.edit_message_text("Turnirni yakunlash bekor qilindi.")
        return

    with db() as con:
        con.execute(
            "UPDATE tournaments SET active=0, ended_at=? WHERE id=?",
            (datetime.now(timezone.utc).isoformat(), tournament_id),
        )
        rows = con.execute(
            "SELECT winner_name, COUNT(*) AS wins FROM results "
            "WHERE tournament_id=? GROUP BY winner_name ORDER BY wins DESC, winner_name COLLATE NOCASE",
            (tournament_id,),
        ).fetchall()

    if not rows:
        text = "🏁 Turnir yakunlandi!\n\nHech qanday g‘olib natijasi qayd etilmadi."
    else:
        highest = rows[0]["wins"]
        champions = [r["winner_name"] for r in rows if r["wins"] == highest]
        ranking = "\n".join(
            f"{i}. {r['winner_name']} — {r['wins']} ta g‘alaba"
            for i, r in enumerate(rows, 1)
        )
        champion_text = "\n".join(f"🏆 {name}" for name in champions)
        text = (
            "🏁 TURNIR YAKUNLANDI!\n\n"
            f"🏆 TURNIR G‘OLIBI(LARI):\n{champion_text}\n"
            f"({highest} ta g‘alaba)\n\n"
            f"📊 UMUMIY REYTING:\n{ranking}"
        )

    await query.edit_message_text(text)


async def watch_result(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = update.effective_message
    chat = update.effective_chat
    if not message or not chat or chat.type == "private" or not message.text:
        return

    # Commands are handled separately.
    if "#startturnir" in message.text.lower() or "#endturnir" in message.text.lower():
        return

    tournament = active_tournament(chat.id)
    if not tournament:
        return

    winners = parse_winners(message.text)
    if not winners:
        return

    recorded = 0
    with db() as con:
        for name in winners:
            try:
                con.execute(
                    "INSERT INTO results(tournament_id, chat_id, message_id, winner_name, recorded_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        tournament["id"],
                        chat.id,
                        message.message_id,
                        name,
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
                recorded += 1
            except sqlite3.IntegrityError:
                # This particular winner from this result message was already counted.
                continue

    if recorded:
        log.info("Recorded %s winner(s) from chat %s", recorded, chat.id)


async def show_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    if not chat or chat.type == "private":
        return
    tournament = active_tournament(chat.id)
    if not tournament:
        await update.effective_message.reply_text("Hozir faol turnir yo‘q.")
        return
    with db() as con:
        rows = con.execute(
            "SELECT winner_name, COUNT(*) AS wins FROM results "
            "WHERE tournament_id=? GROUP BY winner_name ORDER BY wins DESC, winner_name COLLATE NOCASE",
            (tournament["id"],),
        ).fetchall()
    if not rows:
        await update.effective_message.reply_text("Hozircha natijalar qayd etilmagan.")
        return
    ranking = "\n".join(
        f"{i}. {r['winner_name']} — {r['wins']}"
        for i, r in enumerate(rows, 1)
    )
    await update.effective_message.reply_text("📊 Joriy reyting:\n" + ranking)


def main():
    if not BOT_TOKEN:
        raise SystemExit(
            "BOT_TOKEN topilmadi. Avval BOT_TOKEN muhit o‘zgaruvchisini o‘rnating."
        )
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(
        MessageHandler(filters.TEXT & filters.Regex(re.compile(r"#startturnir", re.I)),
                       start_tournament)
    )
    app.add_handler(
        MessageHandler(filters.TEXT & filters.Regex(re.compile(r"#endturnir", re.I)),
                       request_end)
    )
    app.add_handler(
        MessageHandler(filters.TEXT & filters.Regex(re.compile(r"^/reyting(@\w+)?$", re.I)),
                       show_status)
    )
    app.add_handler(CallbackQueryHandler(end_confirmation, pattern=r"^(end|cancel):\d+$"))
    app.add_handler(MessageHandler(filters.TEXT, watch_result))

    log.info("Mafia Tournament Bot is running")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
