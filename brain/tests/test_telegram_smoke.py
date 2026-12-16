"""Commissioning uses an operator challenge before starting the live runner."""
import time
from pathlib import Path

import pytest

from flybot_brain.bot.telegram import FakeTelegram


@pytest.mark.parametrize("case", ["success", "wrong_bot", "webhook", "duplicate", "old", "wrong_marker", "cancel"])
def test_commissioning_pairing(monkeypatch, case):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "sim"))
    from tools import telegram_smoke as smoke

    api = FakeTelegram()
    monkeypatch.setattr(api, "username", lambda: "other" if case == "wrong_bot" else smoke.EXPECTED, raising=False)
    monkeypatch.setattr(api, "has_webhook", lambda: case == "webhook", raising=False)
    monkeypatch.setattr(smoke.secrets, "token_hex", lambda _: "test")
    monkeypatch.setattr("builtins.input", lambda _: "cancel" if case == "cancel" else "sent")
    api.say(999, "/start")
    api.say(999, "flybot-test", chat_type="group")
    api.say(100, "other" if case == "wrong_marker" else "flybot-test",
            date=1 if case == "old" else int(time.time()) + 1)
    if case == "duplicate":
        api.say(999, "flybot-test", date=int(time.time()) + 1)
    if case == "success":
        assert smoke.pair(api).chat_id == 100
    else:
        with pytest.raises(RuntimeError):
            smoke.pair(api)
    assert not api.sent
