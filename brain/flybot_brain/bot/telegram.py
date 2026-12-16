"""Telegram Bot API client: the real one (HTTPS, long polling, standard library only) and a fake for tests.

The poller uses getUpdates and sendMessage. The setup helper also reads getWebhookInfo.
"""
from __future__ import annotations

import json
import logging
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

log = logging.getLogger("flybot_brain.bot")


class TelegramError(Exception):
    """A Telegram call failed (network, HTTP, refused). The runner backs off and retries."""

    def __init__(self, message: str, *, retry_after: int = 0, status: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after
        self.status = status


@dataclass
class Update:
    update_id: int
    chat_id: int
    text: str
    date: int | None = None
    chat_type: str = ""


class TelegramAPI:
    def get_updates(self, offset: int | None, timeout_s: int) -> list[Update]:
        raise NotImplementedError

    def send_message(self, chat_id: int, text: str) -> bool:
        raise NotImplementedError


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class HttpTelegram(TelegramAPI):
    BASE = "https://api.telegram.org"

    def __init__(self, token: str):
        self._url = f"{self.BASE}/bot{token}/"
        self._opener = urllib.request.build_opener(_NoRedirect())

    def _call(self, method: str, params: dict, timeout_s: float) -> dict | None:
        data = urllib.parse.urlencode(params).encode()
        try:
            with self._opener.open(self._url + method, data=data, timeout=timeout_s) as r:
                body = json.load(r)
        except urllib.error.HTTPError as e:
            code = e.code
            with e:
                try:
                    body = json.load(e)
                except (OSError, ValueError):
                    body = {}
            if code == 409:
                raise TelegramError("Telegram conflict. Check for a webhook or another poller.", status=409) from None
            if code != 429:
                log.warning("Telegram %s failed (HTTP %d)", method, code)
                return None
            body = body if isinstance(body, dict) else {}
            params = body.get("parameters")
            delay = params.get("retry_after") if isinstance(params, dict) else None
            raise TelegramError("Telegram rate limited", retry_after=delay if type(delay) is int and delay > 0 else 1) from None
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
            log.warning("Telegram %s failed (%s)", method, type(e).__name__)
            return None
        if not isinstance(body, dict) or body.get("ok") is not True:
            log.warning("Telegram %s refused the request", method)
            return None
        return body

    def username(self) -> str:
        body = self._call("getMe", {}, 10)
        user = body.get("result") if body else None
        if not isinstance(user, dict) or user.get("is_bot") is not True or not isinstance(user.get("username"), str):
            raise TelegramError("getMe failed")
        return user["username"]

    def has_webhook(self) -> bool:
        body = self._call("getWebhookInfo", {}, 10)
        if not body or not isinstance(body.get("result"), dict) or "url" not in body["result"]:
            raise TelegramError("getWebhookInfo failed")
        return bool(body["result"]["url"])

    def get_updates(self, offset: int | None, timeout_s: int) -> list[Update]:
        params = {"timeout": timeout_s, "allowed_updates": json.dumps(["message"])}
        if offset is not None:
            params["offset"] = offset
        body = self._call("getUpdates", params, timeout_s + 5)
        if body is None or not isinstance(body.get("result"), list):
            raise TelegramError("getUpdates failed")
        out = []
        for u in body["result"]:
            if not isinstance(u, dict) or type(u.get("update_id")) is not int:
                continue
            m = u.get("message")
            chat = m.get("chat") if isinstance(m, dict) else None
            sender = m.get("from") if isinstance(m, dict) else None
            if (isinstance(chat, dict) and type(chat.get("id")) is int and isinstance(m.get("text"), str)
                    and chat.get("type") == "private" and type(m.get("date")) is int and not m.get("via_bot")
                    and not m.get("forward_origin") and isinstance(sender, dict) and sender.get("id") == chat["id"]
                    and type(sender.get("id")) is int and sender.get("is_bot") is False):
                out.append(Update(u["update_id"], chat["id"], m["text"], m["date"], "private"))
            else:
                out.append(Update(u["update_id"], 0, ""))       # still consume it
        return out

    def send_message(self, chat_id: int, text: str) -> bool:
        return self._call("sendMessage", {"chat_id": chat_id, "text": text[:4000]}, 15) is not None


@dataclass
class FakeTelegram(TelegramAPI):
    """In-memory Telegram for tests: queue incoming texts, read what the bot sent."""
    incoming: list[Update] = field(default_factory=list)
    sent: list[tuple[int, str]] = field(default_factory=list)
    _next_id: int = 1

    def say(self, chat_id: int, text: str, date: int | None = None, chat_type: str = "private") -> None:
        self.incoming.append(Update(self._next_id, chat_id, text, date if date is not None else int(time.time()),
                                    chat_type))
        self._next_id += 1

    def get_updates(self, offset: int | None, timeout_s: int) -> list[Update]:
        if not self.incoming and timeout_s:
            time.sleep(0.02)
        out = [u for u in self.incoming if offset is None or u.update_id >= offset]
        self.incoming = []
        return out

    def send_message(self, chat_id: int, text: str) -> bool:
        self.sent.append((chat_id, text))
        return True
