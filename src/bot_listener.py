"""Telegram bot listener - Polls for /check commands and replies with data.

Run with: python -m src.bot_listener
"""

import logging
import os
import re
import sys
import time
from datetime import date, timedelta

import requests
from dotenv import load_dotenv

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


def _parse_date(s: str) -> date:
    """Parse DD-MM-YY or DD-MM-YYYY to date."""
    parts = s.split("-")
    if len(parts) != 3:
        raise ValueError(f"Invalid date: {s}")
    d, m, y = int(parts[0]), int(parts[1]), int(parts[2])
    if y < 100:
        y += 2000
    return date(y, m, d)


def _parse_month(s: str) -> tuple[date, date]:
    """Parse MM-YY or MM-YYYY to (first_day, last_day)."""
    parts = s.split("-")
    if len(parts) != 2:
        raise ValueError(f"Invalid month: {s}")
    m, y = int(parts[0]), int(parts[1])
    if y < 100:
        y += 2000
    first = date(y, m, 1)
    if m == 12:
        last = date(y + 1, 1, 1) - timedelta(days=1)
    else:
        last = date(y, m + 1, 1) - timedelta(days=1)
    # Don't go past today
    if last > date.today():
        last = date.today()
    return first, last


def handle_check_command(args_text: str) -> str:
    """Parse /check command args and return formatted report message."""
    from .telegram_bot import build_range_message, build_telegram_message

    args_text = args_text.strip()

    if not args_text:
        # Default: yesterday
        yesterday = date.today() - timedelta(days=1)
        return build_telegram_message(yesterday)

    parts = args_text.split()

    # /check month MM-YY
    if parts[0].lower() == "month" and len(parts) >= 2:
        start, end = _parse_month(parts[1])
        return build_range_message(start, end)

    # /check N (number of days)
    if len(parts) == 1 and parts[0].isdigit():
        n = int(parts[0])
        end = date.today() - timedelta(days=1)
        start = end - timedelta(days=n - 1)
        if n == 1:
            return build_telegram_message(end)
        return build_range_message(start, end)

    # /check DD-MM-YY
    if len(parts) == 1:
        d = _parse_date(parts[0])
        return build_telegram_message(d)

    # /check DD-MM-YY DD-MM-YY (range)
    if len(parts) == 2:
        start = _parse_date(parts[0])
        end = _parse_date(parts[1])
        if start > end:
            start, end = end, start
        if start == end:
            return build_telegram_message(start)
        return build_range_message(start, end)

    return "❌ Usage:\n/check 15-03-26\n/check 7\n/check month 03-26\n/check 01-03-26 15-03-26"


def poll_loop() -> None:
    """Main polling loop - check for new messages and handle /check commands."""
    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not bot_token:
        logger.error("TELEGRAM_BOT_TOKEN not set")
        sys.exit(1)

    # Whitelist: only respond to authorized chats
    allowed_chats_env = os.environ.get("TELEGRAM_ALLOWED_CHATS", "")
    default_chat = os.environ.get("TELEGRAM_CHAT_ID", "")
    allowed_chats = set()
    if allowed_chats_env:
        allowed_chats = {c.strip() for c in allowed_chats_env.split(",") if c.strip()}
    if default_chat:
        allowed_chats.add(default_chat)

    from .telegram_bot import send_telegram_message

    base_url = f"https://api.telegram.org/bot{bot_token}"
    offset = 0

    logger.info("Bot listener started, polling for commands...")
    if allowed_chats:
        logger.info("Allowed chats: %s", allowed_chats)
    else:
        logger.warning("No TELEGRAM_ALLOWED_CHATS set - bot will ignore all messages!")

    while True:
        try:
            resp = requests.get(
                f"{base_url}/getUpdates",
                params={"offset": offset, "timeout": 30},
                timeout=35,
            )
            if resp.status_code != 200:
                logger.error("getUpdates failed: %s", resp.status_code)
                time.sleep(5)
                continue

            data = resp.json()
            if not data.get("ok"):
                logger.error("getUpdates error: %s", data)
                time.sleep(5)
                continue

            for update in data.get("result", []):
                offset = update["update_id"] + 1
                msg = update.get("message", {})
                text = msg.get("text", "")
                chat_id = str(msg.get("chat", {}).get("id", ""))

                # Security: only respond to whitelisted chats
                if allowed_chats and chat_id not in allowed_chats:
                    logger.warning("Blocked command from unauthorized chat: %s", chat_id)
                    continue

                # Handle /help or /?
                if text.startswith("/help") or text.startswith("/?"):
                    help_msg = (
                        "📋 <b>Available Commands</b>\n"
                        "<pre>\n"
                        "/check           Yesterday's report\n"
                        "/check 15-03-26  Report for a date\n"
                        "/check 7         Last 7 days summary\n"
                        "/check month 03-26  Monthly report\n"
                        "/check 01-03-26 15-03-26  Date range\n"
                        "/help            Show this message\n"
                        "</pre>"
                    )
                    send_telegram_message(help_msg, chat_id=chat_id)
                    continue

                if not text.startswith("/check"):
                    continue

                # Extract args after /check
                args = text[6:].strip()
                # Handle @botname suffix: /check@bot_name args
                if args.startswith("@"):
                    args = args.split(" ", 1)[-1] if " " in args else ""

                logger.info(
                    "Command from chat %s: /check %s", chat_id, args
                )

                try:
                    reply = handle_check_command(args)
                except Exception as e:
                    logger.error("Error handling command: %s", e)
                    reply = f"❌ Error: {e}"

                send_telegram_message(reply, chat_id=chat_id)

        except requests.exceptions.Timeout:
            continue
        except KeyboardInterrupt:
            logger.info("Bot listener stopped")
            break
        except Exception as e:
            logger.error("Polling error: %s", e)
            time.sleep(5)


if __name__ == "__main__":
    load_dotenv()
    poll_loop()
