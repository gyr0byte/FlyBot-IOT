r"""Run the Telegram bot on its own (normally it runs inside python -m flybot_brain):

    .venv\Scripts\python -m flybot_brain.bot
"""
from __future__ import annotations

import argparse
import getpass
import logging
import secrets
import signal
import sys
import threading
import time

from flybot_contract import Contract

from ..config import MqttSettings, read_env
from .runner import TOKEN_RE, start_bot
from .telegram import HttpTelegram, TelegramError


def identify_chat() -> int:
    if not sys.stdin.isatty():
        print("Run --chat-id in a standalone interactive terminal.")
        return 1
    try:
        token = read_env().get("TELEGRAM_BOT_TOKEN", "").strip()
    except FileNotFoundError:
        token = ""
    if not TOKEN_RE.fullmatch(token):
        token = getpass.getpass("BotFather token (input hidden): ").strip()
    if not TOKEN_RE.fullmatch(token):
        print("A valid BotFather token is required.")
        return 1
    api = HttpTelegram(token)
    try:
        if api.has_webhook():
            print("A webhook is active. Stop its integration before using long polling.")
            return 1
        marker = f"flybot-setup-{secrets.token_hex(4)}"
        started = int(time.time())
        print(f"Send {marker} to your bot in a private Telegram chat.")
        input("After sending it, press Enter here. ")
        chats = {u.chat_id for u in api.get_updates(None, 0)
                 if u.chat_type == "private" and u.text == marker and u.date >= started}
        if len(chats) != 1:
            print("The matching private message is unavailable. Check the chat and stop any other poller.")
            return 1
        print(f"Set TELEGRAM_ALLOWED_CHAT_ID in the local .env to {chats.pop()}.")
        return 0
    except TelegramError as e:
        print(str(e))                           # HttpTelegram only raises fixed, credential-free messages
        return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chat-id", action="store_true", help="identify a private chat before starting the poller")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    if args.chat_id:
        try:
            return identify_chat()
        except (KeyboardInterrupt, EOFError):
            return 1
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    try:
        robot_id = MqttSettings.from_env(user_key="BOT").robot_id
    except (KeyError, OSError, ValueError):
        logging.error("Check the bot MQTT configuration in the local .env")
        return 1
    runner = start_bot(Contract(robot_id))
    if runner is None:
        return 1
    try:
        stop.wait()
    except KeyboardInterrupt:
        pass
    finally:
        runner.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
