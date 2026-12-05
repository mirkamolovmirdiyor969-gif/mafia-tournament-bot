# Mafia Tournament Bot

Telegram bot that tracks Mafia game wins independently in each group.

## Commands
- `/start` — show help
- `#startturnir` — start a tournament (only the Telegram group owner)
- `#endturnir` — request tournament finish; the owner confirms, then the bot posts the leaderboard and all tied champions

The bot counts names only inside the `G'oliblar:` section of completed-game messages. Expected winner line format: `Player Name - Role`.

## Free deployment

This version uses a Render **Free Web Service** with Telegram webhooks and a Neon PostgreSQL database.

Render settings:
- Build command: `pip install -r requirements.txt`
- Start command: `python bot.py`
- Plan: `Free`
- Environment variables:
  - `BOT_TOKEN`: your BotFather token
  - `DATABASE_URL`: Neon PostgreSQL connection string (include SSL mode if Neon provides it)

A Free Render Web Service can sleep after 15 minutes without inbound traffic and may take about a minute to wake up. This can make the first response after a quiet period slower. Free Render filesystems are temporary, so tournament data is stored in PostgreSQL rather than a local SQLite file.

Neon's Free plan currently requires no credit card and includes 1 GB storage and 100 compute-hours per project. Keep usage within the free limits.

## Telegram setup
1. Add the bot to each Mafia group.
2. In BotFather, use `/setprivacy` → choose the bot → **Disable**, so it can read game-result messages. Alternatively, make it an administrator.
3. The bot needs permission to read messages. It does not need permission to delete messages or manage members.

Keep the bot token and database connection string secret. Never commit them to this repository.
