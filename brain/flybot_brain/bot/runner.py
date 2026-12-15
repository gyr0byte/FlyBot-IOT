"""Telegram long polling and the bot's dedicated MQTT connection."""
from __future__ import annotations

import logging
import queue
import re
import socket
import threading
import time
from dataclasses import dataclass, field

import paho.mqtt.client as mqtt
from paho.mqtt.enums import CallbackAPIVersion

from flybot_contract import Contract, ContractError, StreamTracker

from ..config import MqttSettings, read_env
from .core import CONTROL, SUBSCRIBE, Bot, BotConfig, Publish, Reply, command
from .telegram import HttpTelegram, TelegramAPI, TelegramError

log = logging.getLogger("flybot_brain.bot")
TOKEN_RE: re.Pattern[str] = re.compile(r"[1-9][0-9]{4,}:[A-Za-z0-9_-]{30,}")
COMMAND_AGE_S = 15
PUBACK_TIMEOUT_S = 3.0
MESSAGE_AGE_S = 45
UNCONFIRMED = "MQTT delivery unconfirmed. Check robot or brain state before trying again."


def bot_settings(env: dict[str, str] | None = None) -> tuple[str, frozenset[int]] | None:
    try:
        env = env if env is not None else read_env()
    except FileNotFoundError:
        return None
    token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
    chats = [part.strip() for part in env.get("TELEGRAM_ALLOWED_CHAT_ID", "").split(",")]
    if not TOKEN_RE.fullmatch(token) or any(not re.fullmatch(r"[1-9][0-9]{0,15}", part) for part in chats):
        return None
    return token, frozenset(map(int, chats))


@dataclass
class Pending:
    publish: Publish
    deadline: float
    done: threading.Event = field(default_factory=threading.Event)
    mid: int | None = None
    result: str = "MQTT unavailable. No command submitted."

    def finish(self, result: str) -> None:
        self.result = result
        self.done.set()


class BotRunner:
    def __init__(self, settings: MqttSettings, contract: Contract, bot: Bot, telegram: TelegramAPI,
                 client_factory=None, poll_timeout_s: int = 15, backoff_s: tuple[float, float] = (1.0, 60.0),
                 send_tries: int = 3, *, wall=time.time, max_outgoing: int = 64):
        self.settings, self.contract, self.bot, self.telegram = settings, contract, bot, telegram
        self.client_factory = client_factory or self._new_client
        self.poll_timeout_s, self.backoff_s, self.send_tries = poll_timeout_s, backoff_s, send_tries
        self.wall = wall
        self.errors = self.dropped = 0
        self._lock = threading.RLock()
        self._last_error_log = float("-inf")
        self._stop = threading.Event()
        self.outq: queue.Queue[tuple[float, Reply]] = queue.Queue(maxsize=max_outgoing)
        self.threads: list[threading.Thread] = []
        self.client = None
        self.pending: Pending | None = None
        self.connected_after: int | None = None
        self.controls_after = int(wall())
        self.offset: int | None = None
        self.last_update_at = wall()
        self.poll_failed = False
        self.telegram_after = 0.0
        self.alert_at: dict[tuple, float] = {}
        self.streams = StreamTracker()

    def _new_client(self):
        # MQTT 5 carries negative PUBACK reasons. Use a fresh, clean client after every disconnect.
        client = mqtt.Client(CallbackAPIVersion.VERSION2, client_id=f"flybot-{self.settings.robot_id}-bot",
                             protocol=mqtt.MQTTv5, reconnect_on_failure=False)
        client.connect_timeout = PUBACK_TIMEOUT_S
        client.username_pw_set(self.settings.user, self.settings.password)
        return client

    def start(self) -> None:
        self.controls_after = int(self.wall())
        for target, name in ((self._mqtt, "bot-mqtt"), (self._poll, "bot-poll"), (self._send, "bot-send")):
            thread = threading.Thread(target=target, name=name, daemon=True)
            thread.start()
            self.threads.append(thread)
        log.info("telegram bot running for %d private chat(s)", len(self.bot.cfg.allowed_chats))

    def stop(self) -> None:
        self._stop.set()
        with self._lock:
            self._clear_mqtt()
        deadline = time.monotonic() + 2
        for thread in self.threads:
            thread.join(max(0, deadline - time.monotonic()))

    def _failed(self, operation: str, error: Exception) -> None:
        self.errors += 1
        now = time.monotonic()
        if now - self._last_error_log >= 10:
            self._last_error_log = now
            # Exceptions and API response bodies may include URLs, credentials or chat text.
            log.warning("bot %s failed (%s); errors=%d", operation, type(error).__name__, self.errors)

    def _enqueue(self, reply: Reply) -> None:
        if self._stop.is_set():
            return
        try:
            self.outq.put_nowait((time.monotonic() + MESSAGE_AGE_S, reply))
        except queue.Full:
            self.dropped += 1
            self._failed("outgoing queue", queue.Full())

    # ------------------------------------------------------------- MQTT thread

    def _mqtt(self) -> None:
        delay = self.backoff_s[0]
        while not self._stop.is_set():
            client = None
            try:
                client = self.client_factory()
                self.client = client
                client.on_connect = self._on_connect
                client.on_subscribe = self._on_subscribe
                client.on_message = self._on_message
                client.on_publish = self._on_publish
                client.on_disconnect = self._on_disconnect
                if client.connect(self.settings.host, self.settings.port, keepalive=10) == mqtt.MQTT_ERR_SUCCESS:
                    deadline = time.monotonic() + PUBACK_TIMEOUT_S
                    while not self._stop.is_set() and client.loop(timeout=0.1) == mqtt.MQTT_ERR_SUCCESS:
                        with self._lock:
                            if self._stop.is_set():
                                break
                            if self.bot.connected:
                                delay = self.backoff_s[0]
                                if not self._send_pending(client):
                                    break
                            elif time.monotonic() >= deadline:
                                break
            except Exception as e:
                self._failed("MQTT connection", e)
            finally:
                with self._lock:
                    self._clear_mqtt()
                if client is not None:
                    try:
                        # Stop socket writes before disconnect can flush Paho's outgoing packets.
                        sock = client.socket()
                        if sock is not None:
                            try:
                                sock.shutdown(socket.SHUT_RDWR)
                            except OSError:
                                pass
                        client.disconnect()
                    except Exception as e:
                        self._failed("MQTT disconnect", e)
            self._stop.wait(delay)
            delay = min(delay * 2, self.backoff_s[1])

    def _clear_mqtt(self) -> None:
        self.bot.disconnected()
        self.streams = StreamTracker()
        self.connected_after = None
        if self.pending:
            self.pending.finish(UNCONFIRMED if self.pending.mid is not None else self.pending.result)
            self.pending = None

    def _on_connect(self, client, userdata, flags, reason, properties):
        if not reason.is_failure:
            result, _ = client.subscribe([(self.contract.topic(name), 1) for name in SUBSCRIBE])
            if result != mqtt.MQTT_ERR_SUCCESS:
                log.warning("bot could not subscribe to MQTT")

    def _on_subscribe(self, client, userdata, mid, reasons, properties):
        if len(reasons) == len(SUBSCRIBE) and all(not reason.is_failure for reason in reasons):
            with self._lock:
                if not self._stop.is_set():
                    self.connected_after = int(self.wall())
                    self.bot.connected = True

    def _on_disconnect(self, client, userdata, flags, reason, properties):
        with self._lock:
            self._clear_mqtt()

    def _on_message(self, client, userdata, message):
        try:
            name = self.contract.name_of(message.topic)
            if name not in SUBSCRIBE or self._stop.is_set():
                return
            try:
                msg = self.contract.decode(name, message.payload)
            except ContractError:
                if name == "cmd/mode":
                    with self._lock:
                        self.bot.mode_valid = False
                return
            with self._lock:
                if msg.get("st") != "offline":
                    key = (name, msg["src"]) if name == "cmd/mode" else (name,)
                    stream_args = key, msg["seq"], msg["up"], int(time.monotonic() * 1000), (
                        None if name == "cmd/mode" else msg.get("bid"))
                    if message.retain:
                        self.streams.remember(*stream_args)
                    elif not self.streams.accept(*stream_args):
                        return
                replies = self.bot.on_mqtt(name, msg, bool(message.retain))
                if replies:
                    key = name, msg.get("e"), msg.get("cut"), msg.get("st"), msg.get("lag", 0) > self.bot.cfg.lag_alert
                    now = time.monotonic()
                    if now - self.alert_at.get(key, float("-inf")) >= 5:
                        self.alert_at[key] = now
                        for reply in replies:
                            self._enqueue(reply)
        except Exception as e:
            self._failed("message handling", e)

    def _send_pending(self, client) -> bool:
        """Run on the MQTT thread with the state lock held."""
        request = self.pending
        if request is None:
            return True
        if time.monotonic() >= request.deadline:
            return False                     # discard this client and its QoS 1 queue
        if request.mid is not None:
            return True
        command_msg = request.publish
        refusal = (self.bot.stop_refusal() if command_msg.name == "cmd/mode" else self.bot.brain_command_refusal())
        if refusal:
            request.finish(refusal)
            self.pending = None
            return True
        payload = self.contract.encode(command_msg.name, command_msg.msg)
        try:
            info = client.publish(self.contract.topic(command_msg.name), payload,
                                  qos=command_msg.qos, retain=command_msg.retain)
        except Exception as e:
            self._failed("MQTT publish", e)
            request.finish(UNCONFIRMED)
            self.pending = None
            return False
        if info.rc != mqtt.MQTT_ERR_SUCCESS:
            request.finish("MQTT publish failed. No broker acceptance confirmed.")
            self.pending = None
            return False                     # Paho can queue a QoS 1 packet even when publish reports failure
        request.mid = info.mid
        return True

    def _on_publish(self, client, userdata, mid, reason, properties):
        with self._lock:
            if self.pending is None or self.pending.mid != mid:
                return
            result = ("MQTT broker rejected the command." if reason.is_failure else
                      "MQTT broker acknowledged the command. Check robot or brain state for execution.")
            self.pending.finish(result)
            self.pending = None

    # ------------------------------------------------------------- Telegram threads

    def handle_update(self, chat_id: int, text: str, date: int | None = None) -> None:
        if chat_id not in self.bot.cfg.allowed_chats or self._stop.is_set():
            return
        try:
            request = None
            with self._lock:
                cmd = command(text)
                now = self.wall()
                cutoff = max(self.controls_after, self.connected_after or 0)
                if cmd in CONTROL and cmd != "/resume" and (date is None or date <= cutoff
                                                            or not -5 <= now - date <= COMMAND_AGE_S):
                    replies, pubs = [Reply(chat_id, "Expired control message. Send a new command.")], []
                else:
                    replies, pubs = self.bot.on_text(chat_id, text)
                if pubs:
                    if self.pending is None:
                        remaining = min(PUBACK_TIMEOUT_S, COMMAND_AGE_S - (now - date))
                        request = Pending(pubs[0], time.monotonic() + remaining)
                        self.pending = request
                    else:
                        replies = [Reply(chat_id, "MQTT command still pending. Check state before trying again.")]
            if request:
                ended = request.done.wait(PUBACK_TIMEOUT_S)
                replies = [Reply(chat_id, request.result if ended else UNCONFIRMED)]
        except Exception as e:
            self._failed("command handling", e)
            replies = [Reply(chat_id, "Command failed. Check robot or brain state before trying again.")]
        for reply in replies:
            self._enqueue(reply)

    def _wait_for_telegram(self, deadline: float = float("inf")) -> bool:
        while not self._stop.is_set():
            now = time.monotonic()
            delay = self.telegram_after - now
            if now >= deadline or self.telegram_after >= deadline:
                return False
            if delay <= 0:
                return True
            self._stop.wait(delay)
        return False

    def _telegram_failed(self, operation: str, error: Exception) -> None:
        if isinstance(error, TelegramError):
            if error.retry_after:
                with self._lock:
                    self.telegram_after = max(self.telegram_after, time.monotonic() + error.retry_after)
            if error.status == 409:
                operation += " conflict (check for another poller or a webhook)"
        self._failed(operation, error)

    def poll_once(self) -> bool:
        if not self._wait_for_telegram():
            return True
        if self.wall() - self.last_update_at >= 6 * 86400:
            self.offset = None                 # Telegram can assign a new random ID after a week
        try:
            updates = self.telegram.get_updates(self.offset, self.poll_timeout_s)
        except Exception as e:
            self.poll_failed = True
            self._telegram_failed("Telegram poll", e)
            return False
        if self.poll_failed:
            self.controls_after = int(self.wall())
            self.poll_failed = False
        for update in sorted(updates, key=lambda u: u.update_id):
            if self._stop.is_set():
                break
            if self.offset is not None and update.update_id < self.offset:
                continue
            self.offset = update.update_id + 1
            self.last_update_at = self.wall()
            if update.chat_type == "private" and update.text:
                self.handle_update(update.chat_id, update.text, update.date)
        return True

    def _poll(self) -> None:
        delay = self.backoff_s[0]
        while not self._stop.is_set():
            if self.poll_once():
                delay = self.backoff_s[0]
            else:
                self._stop.wait(delay)
                delay = min(delay * 2, self.backoff_s[1])

    def send_once(self, reply: Reply, deadline: float | None = None) -> bool:
        deadline = deadline if deadline is not None else time.monotonic() + MESSAGE_AGE_S
        delay = self.backoff_s[0]
        for attempt in range(self.send_tries):
            if not self._wait_for_telegram(deadline):
                break
            try:
                if self.telegram.send_message(reply.chat_id, reply.text):
                    return True
            except Exception as e:
                self._telegram_failed("Telegram send", e)
            if attempt + 1 < self.send_tries and not self._stop.wait(delay):
                delay = min(delay * 2, self.backoff_s[1])
        self.dropped += 1
        return False

    def _send(self) -> None:
        while not self._stop.is_set():
            try:
                deadline, reply = self.outq.get(timeout=0.2)
            except queue.Empty:
                continue
            self.send_once(reply, deadline)


def start_bot(contract: Contract) -> BotRunner | None:
    """Start with explicitly configured private chats. Failures leave the brain running."""
    runner = None
    try:
        config = bot_settings()
        if config is None:
            log.info("telegram bot not started: configure a bot token and private chat IDs in .env")
            return None
        token, chats = config
        runner = BotRunner(MqttSettings.from_env(user_key="BOT"), contract, Bot(contract, BotConfig(chats)),
                           HttpTelegram(token))
        runner.start()
        return runner
    except Exception as e:
        log.error("telegram bot not started (%s); the brain runs without it", type(e).__name__)
        if runner:
            runner.stop()
        return None
