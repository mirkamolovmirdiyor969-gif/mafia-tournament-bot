# Mafia Tournament Bot

**Muallif: Mirdiyor Mirkamolov**

Telegram bot that tracks Mafia game wins independently in each group.

## Commands
- `/start` — show help
- `#startturnir` — start a tournament (only the Telegram group owner)
- `#endturnir` — request tournament finish; the owner confirms, then the bot posts the leaderboard and all tied champions

The bot counts names in the `G'oliblar:` section of completed-game messages. Expected winner line format: `Player Name - Role`.

## Free Render deployment
This bot runs as a Render **Free Web Service** and receives Telegram updates through webhooks.

- Build command: `pip install -r requirements.txt`
- Start command: `python bot.py`
- Plan: `Free`
- Environment variable: `BOT_TOKEN` = the BotFather token

The bot does not need a separate database account. Tournament data is stored in a bot-owned pinned message in each group. The data is inside a Telegram spoiler, but group members can reveal it. Do not delete or unpin this message. The bot must be an administrator with permission to pin messages.

Free Render web services sleep after 15 minutes without incoming requests and may take about a minute to wake up. This means the bot can respond more slowly after a quiet period. Render's free filesystem is temporary, but tournament records are stored in Telegram rather than on that filesystem.

## Telegram setup
1. Add the bot to each Mafia group.
2. In BotFather, use `/setprivacy` → choose the bot → **Disable**, so it can read game-result messages.
3. Make the bot an administrator and allow it to pin messages.

Keep the bot token secret. Never commit it to this repository.
