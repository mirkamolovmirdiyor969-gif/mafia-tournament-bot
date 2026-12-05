# Mafia Tournament Bot

Telegram bot that tracks Mafia game wins independently in each group.

## Commands
- `/start` — show help
- `#startturnir` — start a tournament (only the Telegram group owner)
- `#endturnir` — request tournament finish; the owner confirms, then the bot posts the leaderboard and all tied champions

The bot counts names only inside the `G'oliblar:` section of completed-game messages. Expected winner line format: `Player Name - Role`.

## Deploy on Render
Create a **Background Worker** from this GitHub repository:
- Build command: `pip install -r requirements.txt`
- Start command: `python bot.py`
- Add environment variable: `BOT_TOKEN` = your BotFather token

For persistent statistics, attach a persistent disk and set `DB_PATH` to a file on that disk, for example `/var/data/mafia_tournament.sqlite3`. Without a persistent disk, SQLite data may be lost when the worker is redeployed or restarted.

## Telegram setup
1. Add the bot to each Mafia group.
2. In BotFather, use `/setprivacy` → choose the bot → **Disable**, so it can read game-result messages. Alternatively, make it an administrator.
3. The bot needs permission to read messages. It does not need permission to delete messages or manage members.

Keep the bot token secret. Never commit it to this repository.
