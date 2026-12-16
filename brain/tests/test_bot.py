"""Telegram bot (Phase 10): commands, alerts, access control, runner; with a fake Telegram."""
from __future__ import annotations

import types
import time
import urllib.error
from io import BytesIO

import paho.mqtt.client as mqtt
import pytest

from flybot_brain.bot.core import Bot, BotConfig, Publish, Reply
from flybot_brain.bot.runner import BotRunner, Pending, bot_settings
from flybot_brain.bot.telegram import FakeTelegram, HttpTelegram, TelegramError, Update
from flybot_brain.config import MqttSettings
from flybot_contract import Contract

C = Contract()
ME, FRIEND, STRANGER = 111, 222, 999
BID = 2847193551


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(**cfg):
    clock = Clock()
    bot = Bot(C, BotConfig(frozenset({ME, FRIEND}), **cfg), clock=clock)
    bot.connected = True
    return bot, clock


def status(st="cloud", up=3_723_000, seq=1, bat=7.6):
    if st == "offline":
        return {"v": 3, "seq": 0, "up": 100, "bid": BID, "st": "offline"}
    return {"v": 3, "seq": seq, "up": up, "bid": BID, "st": st, "m": "auto", "rssi": -58, "heap": 1, "bat": bat,
            "rtt": 12.0, "crtt": 20.0, "fw": "0.1.0", "hab": 0.1}


def brain_status(st="online", lag=0):
    if st == "offline":
        return {"v": 3, "seq": 0, "up": 1, "st": "offline"}
    return {"v": 3, "seq": 1, "up": 5000, "st": "online", "ctrl": "neural", "tick": 5.0, "ovr": 0, "sens": "ok", "lag": lag}


def brain_state(pref=None, **kw):
    m = {"v": 5, "seq": 1, "up": 6000, "hun": 0.42, "fear": 0.1, "hab": 0.2, "slp": False, "dec": "seek",
         "why": ["odour_l"], "spk": {}, "les": [], "pref": pref or {}, "rs": 7, "ack": None}
    m.update(kw)
    return m


def prime(bot):
    bot.on_mqtt("status", status())
    bot.on_mqtt("brain/status", brain_status())


def event(e, **f):
    return {"v": 3, "seq": 1, "up": 1, "bid": BID, "e": e, **f}


def texts(replies):
    return [r.text for r in replies]


# ----------------------------------------------------------------------------- commands

@pytest.mark.parametrize("cmd, name, field", [("/good", "reward", ("r", 1)), ("/bad", "reward", ("r", -1)),
                                              ("/sleep", "brain/sleep", ("s", True)), ("/wake", "brain/sleep", ("s", False)),
                                              ("/stop", "cmd/mode", ("m", "estop"))])
def test_commands_publish_contract_valid_messages(cmd, name, field):
    bot, _ = make()
    prime(bot)
    replies, pubs = bot.on_text(ME, cmd)
    assert replies == []                       # the runner replies after the broker outcome
    (p,) = pubs
    C.validate(p.name, p.msg)
    assert p.name == name and p.msg[field[0]] == field[1] and p.msg["src"] == "bot"
    assert p.retain == (name == "cmd/mode") and p.qos == 1


def mode(m, src):
    return {"v": 3, "bid": 7, "rs": 0, "seq": 1, "up": 1, "m": m, "src": src}


@pytest.mark.parametrize("retained", [False, True])
def test_resume_requires_dashboard_even_with_a_broker_echo_of_bot_estop(retained):
    bot, _ = make()
    prime(bot)
    assert bot.on_text(ME, "/stop")[1]
    assert bot.mode is None                     # publishing intent confers no ownership
    assert bot.on_text(ME, "/resume")[1] == []
    bot.on_mqtt("cmd/mode", mode("estop", "bot"), retained=retained)
    replies, pubs = bot.on_text(ME, "/resume")
    assert pubs == [] and "dashboard" in replies[0].text


def test_resume_refuses_a_dashboard_estop():
    bot, _ = make()
    bot.on_mqtt("cmd/mode", mode("estop", "dash-3fa2c1"), retained=True)
    replies, pubs = bot.on_text(ME, "/resume")
    assert pubs == [] and "dashboard" in replies[0].text


def test_dashboard_estop_after_a_bot_estop_belongs_to_the_dashboard():
    bot, _ = make()
    bot.on_text(ME, "/stop")
    bot.on_mqtt("cmd/mode", mode("estop", "dash-3fa2c1"))
    assert bot.on_text(ME, "/resume")[1] == []


def test_stop_does_not_take_over_a_dashboard_estop():
    bot, _ = make()
    bot.on_mqtt("cmd/mode", mode("estop", "dash-3fa2c1"), retained=True)
    replies, pubs = bot.on_text(ME, "/stop")
    assert pubs == [] and "dashboard" in replies[0].text                   # still stopped; nothing re-sent
    assert bot.on_text(ME, "/resume")[1] == []


def test_retained_state_mismatch_staleness_and_disconnect_are_fail_closed():
    bot, clock = make()
    bot.on_mqtt("status", status(), retained=True)
    bot.on_mqtt("brain/status", brain_status(), retained=True)
    assert "status unavailable" in bot.status_text()
    assert bot.on_text(ME, "/stop")[1] == bot.on_text(ME, "/wake")[1] == []
    prime(bot)
    bot.on_mqtt("cmd/mode", mode("manual", "dash-3fa2c1"))
    assert "Mode or ownership unconfirmed" in bot.status_text()
    assert bot.on_text(ME, "/stop")[1] == []
    bot.on_mqtt("cmd/mode", mode("auto", "dash-3fa2c1"))
    assert bot.on_text(ME, "/stop")[1]
    clock.t += 26
    assert "stale" in bot.status_text() and bot.on_text(ME, "/stop")[1] == []
    bot.disconnected()
    assert "MQTT unavailable" in bot.status_text() and "7.6" not in bot.status_text()
    assert bot.mode is bot.mode_src is None and bot.on_text(ME, "/resume")[1] == []


def test_seq_counts_per_topic():
    bot, _ = make()
    prime(bot)
    seqs = [bot.on_text(ME, "/good")[1][0].msg["seq"] for _ in range(3)] + [bot.on_text(ME, "/sleep")[1][0].msg["seq"]]
    assert seqs == [0, 1, 2, 0]


def test_strangers_are_ignored():
    bot, _ = make()
    assert bot.on_text(STRANGER, "/stop") == ([], [])


def test_help_unknown_and_bot_suffix():
    bot, _ = make()
    prime(bot)
    assert "/status" in bot.on_text(ME, "/help")[0][0].text
    assert "Unknown command" in bot.on_text(ME, "/dance")[0][0].text
    assert bot.on_text(ME, "/good@FlyBotBot")[1][0].msg["r"] == 1


@pytest.mark.parametrize("text", ["/wake now", "/sleep\n/wake", "/bad@", "/good@@bot", "/wake@!"])
def test_malformed_control_cannot_publish(text):
    bot, _ = make()
    prime(bot)
    replies, pubs = bot.on_text(ME, text)
    assert not pubs and "Unknown command" in replies[0].text


def test_authenticated_username(monkeypatch):
    tg = HttpTelegram("dummy")
    monkeypatch.setattr(tg, "_call", lambda method, *_: {"result": {"username": method, "is_bot": True}})
    assert tg.username() == "getMe"
    monkeypatch.setattr(tg, "_call", lambda *_: {"result": {"username": "human"}})
    with pytest.raises(TelegramError):
        tg.username()


def test_status_reports_state_hunger_fear_battery_uptime():
    bot, _ = make()
    assert "Robot: status unavailable" in bot.status_text()
    bot.on_mqtt("status", status())
    bot.on_mqtt("brain/status", brain_status(lag=3))
    bot.on_mqtt("brain/state", brain_state(les=["mb"]))
    text = bot.on_text(ME, "/status")[0][0].text
    for part in ("cloud", "7.6 V", "up 1h02m", "Hunger 0.42", "fear 0.10", "habituation 0.20", "lag 3", "seek", "mb"):
        assert part in text, part


def test_learned_summary():
    bot, clock = make()
    prime(bot)
    bot.on_mqtt("brain/state", brain_state())
    assert "Nothing learned" in bot.on_text(ME, "/learned")[0][0].text
    bot.on_mqtt("brain/state", brain_state(pref={"lt": -0.62, "odr": 0.05}))
    text = bot.on_text(ME, "/learned")[0][0].text
    assert "the light: bad (-0.62)" in text and "the odour: neutral (+0.05)" in text
    clock.t += 4
    assert "unavailable" in bot.learned_text()


# ----------------------------------------------------------------------------- alerts

def test_robot_offline_and_online_alert_once_per_change():
    bot, _ = make()
    assert bot.on_mqtt("status", status(), retained=True) == []            # first sight: no alert
    assert bot.on_mqtt("status", status(seq=2)) == []
    off = bot.on_mqtt("status", status("offline"))
    assert texts(off) == ["🔴 Robot went offline."] * 2 and {r.chat_id for r in off} == {ME, FRIEND}
    assert bot.on_mqtt("status", status("offline")) == []
    assert texts(bot.on_mqtt("status", status(seq=3)))[0] == "🟢 Robot is back online."


def test_low_battery_and_fallback_alerts():
    bot, _ = make()
    assert "low: 6.70 V" in bot.on_mqtt("events", event("low_battery", bat=6.7, cut=False))[0].text
    assert "cut-off" in bot.on_mqtt("events", event("low_battery", bat=6.3, cut=True))[0].text
    assert "fallback (cmd timeout)" in bot.on_mqtt("events", event("fallback_on", why="cmd_timeout"))[0].text
    assert "ended after 12 s" in bot.on_mqtt("events", event("fallback_off", dur=12250))[0].text


def test_escape_alerts_are_rate_limited():
    bot, clock = make(escape_window_s=60)
    esc = event("escape", ttc=400, d=31.0, lat=2.0, resp=1.0, hab=0.0)
    assert len(bot.on_mqtt("events", esc)) == 2                            # one per chat
    for _ in range(4):
        clock.t += 5
        assert bot.on_mqtt("events", esc) == []
    clock.t += 60
    assert "+4 more" in bot.on_mqtt("events", esc)[0].text
    habituated = event("escape", ttc=400, d=31.0, resp=0.0, hab=0.9)
    clock.t += 120
    assert bot.on_mqtt("events", habituated) == []                         # detected but no escape: no alert


def test_brain_lag_and_brain_offline_alerts():
    bot, _ = make(lag_alert=40)
    assert bot.on_mqtt("brain/status", brain_status(lag=0)) == []
    assert "falling behind: 57" in bot.on_mqtt("brain/status", brain_status(lag=57))[0].text
    assert bot.on_mqtt("brain/status", brain_status(lag=80)) == []         # once
    assert "caught up" in bot.on_mqtt("brain/status", brain_status(lag=2))[0].text
    assert "Brain went offline" in bot.on_mqtt("brain/status", brain_status("offline"))[0].text


def test_learned_preference_alert_once_and_rearmed():
    bot, _ = make()
    assert bot.on_mqtt("brain/state", brain_state(pref={"lt": -0.3})) == []
    a = bot.on_mqtt("brain/state", brain_state(pref={"lt": -0.55}))
    assert texts(a)[0] == "🎓 Learned: the light = bad (-0.55)."
    assert bot.on_mqtt("brain/state", brain_state(pref={"lt": -0.8})) == []
    assert bot.on_mqtt("brain/state", brain_state(pref={"lt": -0.1})) == []     # re-armed below 0.25
    assert "good" in bot.on_mqtt("brain/state", brain_state(pref={"lt": 0.6}))[0].text


# ----------------------------------------------------------------------------- settings and runner

def test_bot_settings_need_a_real_token_and_a_chat():
    assert bot_settings({"TELEGRAM_BOT_TOKEN": "replace-with-token-from-botfather",
                         "TELEGRAM_ALLOWED_CHAT_ID": "000000000"}) is None
    real = "123456789:AAH" + "x" * 32
    assert bot_settings({"TELEGRAM_BOT_TOKEN": real, "TELEGRAM_ALLOWED_CHAT_ID": ""}) is None
    for invalid in ("111, -222", "111, x", "111,", "0000"):
        assert bot_settings({"TELEGRAM_BOT_TOKEN": real, "TELEGRAM_ALLOWED_CHAT_ID": invalid}) is None
    assert bot_settings({"TELEGRAM_BOT_TOKEN": real, "TELEGRAM_ALLOWED_CHAT_ID": "111, 222"}) == (real, frozenset({111, 222}))


class FakeMqtt:
    def __init__(self, rc=mqtt.MQTT_ERR_SUCCESS):
        self.published = []
        self.rc = rc

    def publish(self, topic, payload, qos=0, retain=False):
        self.published.append((topic, payload, qos, retain))
        return types.SimpleNamespace(rc=self.rc, mid=7)


def make_runner(tg=None, **kwargs):
    bot, wall = make()
    prime(bot)
    tg = tg if tg is not None else FakeTelegram()
    runner = BotRunner(MqttSettings("127.0.0.1", 1883, "bot", "x"), C, bot, tg, wall=wall,
                       poll_timeout_s=0, **kwargs)
    return runner, tg, wall


def deliver(runner, name, msg, retained=False):
    wire = types.SimpleNamespace(topic=C.topic(name), payload=C.encode(name, msg), retain=retained)
    runner._on_message(None, None, wire)


@pytest.mark.parametrize("rc,rejected", [(mqtt.MQTT_ERR_SUCCESS, False), (mqtt.MQTT_ERR_SUCCESS, True),
                                         (mqtt.MQTT_ERR_NO_CONN, False)])
def test_mqtt_outcome_and_qos(rc, rejected):
    r, _, _ = make_runner()
    client = FakeMqtt(rc)
    p = r.bot.on_text(ME, "/stop")[1][0]
    request = r.pending = Pending(p, time.monotonic() + 3)
    assert r._send_pending(client) is (rc == mqtt.MQTT_ERR_SUCCESS)
    (topic, payload, qos, retain), = client.published
    assert topic == C.topic("cmd/mode") and retain and qos == 1 and C.decode("cmd/mode", payload)["m"] == "estop"
    if rc == mqtt.MQTT_ERR_SUCCESS:
        assert not request.done.is_set()
        r._on_publish(client, None, 7, types.SimpleNamespace(is_failure=rejected), None)
        assert ("rejected" if rejected else "acknowledged") in request.result
    else:
        assert "publish failed" in request.result
    assert request.done.is_set()


def test_dashboard_race_rechecked_before_stop_reaches_socket():
    r, _, _ = make_runner()
    p = r.bot.on_text(ME, "/stop")[1][0]
    request = r.pending = Pending(p, time.monotonic() + 3)
    deliver(r, "cmd/mode", mode("estop", "dash-3fa2c1"))
    client = FakeMqtt()
    assert r._send_pending(client)
    assert "dashboard" in request.result and request.done.is_set() and client.published == []


def test_disconnect_cancels_unacknowledged_control():
    r, _, _ = make_runner()
    client = FakeMqtt()
    p = r.bot.on_text(ME, "/good")[1][0]
    request = r.pending = Pending(p, time.monotonic() + 3)
    assert r._send_pending(client)
    r._on_disconnect(client, None, None, None, None)
    assert request.done.is_set() and "unconfirmed" in request.result
    new_client = FakeMqtt()
    assert r._send_pending(new_client) and new_client.published == []


def test_duplicate_live_heartbeat_does_not_refresh_robot_state():
    r, _, clock = make_runner()
    deliver(r, "status", status())
    clock.t += 26
    deliver(r, "status", status())
    assert "stale" in r.bot.status_text()
    deliver(r, "status", status(seq=2))
    assert "reported mode auto" in r.bot.status_text()


def test_age_auth_and_duplicates_conservatively_filter_updates(monkeypatch):
    r, tg, wall = make_runner()
    handled = []
    monkeypatch.setattr(r.bot, "on_text", lambda chat, text: (handled.append((chat, text)) or [], []))
    r.connected_after = 1010
    wall.t = 1020
    tg.incoming = [Update(20, ME, "/good", 1019, "private"), Update(13, ME, "/bad", 990, "private"),
                   Update(17, ME, "/wake", 1009, "private"), Update(18, ME, "/sleep", None, "private"),
                   Update(19, ME, "/good", 1019, "group"), Update(16, STRANGER, "/stop", 1019, "private"),
                   Update(20, ME, "/good", 1019, "private")]
    assert r.poll_once() and r.offset == 21
    tg.incoming = [Update(20, ME, "/bad", 1019, "private")]
    assert r.poll_once() and handled == [(ME, "/good")]
    assert r.outq.qsize() == 3
    r.poll_failed = True
    tg.incoming = [Update(21, ME, "/sleep", 1020, "private")]
    assert r.poll_once() and handled == [(ME, "/good")]


def test_alert_storm_and_outgoing_queue_stay_bounded():
    r, _, _ = make_runner(max_outgoing=3)
    for seq in range(20):
        deliver(r, "events", {**event("low_battery", bat=6.6, cut=False), "seq": seq})
    assert r.outq.qsize() == 2
    for _ in range(20):
        r.handle_update(ME, "/help")
    assert r.outq.qsize() == 3 and r.dropped == 19
    assert "6.60 V" in r.outq.get_nowait()[1].text


def test_http_rate_limit_conflict_and_logs_never_expose_token(monkeypatch, caplog):
    marker = "sensitive-test-marker"
    client = HttpTelegram(marker)

    def fail(code, body):
        def request(url, **kwargs):
            raise urllib.error.HTTPError(url, code, marker, {}, BytesIO(body))
        monkeypatch.setattr(client._opener, "open", request)

    fail(429, b'{"parameters":{"retry_after":9}}')
    with pytest.raises(TelegramError) as caught:
        client.send_message(ME, "message")
    assert caught.value.retry_after == 9 and marker not in str(caught.value)
    fail(409, b"untrusted")
    with pytest.raises(TelegramError, match="conflict"):
        client.get_updates(None, 1)
    fail(401, b"untrusted")
    assert not client.send_message(ME, "message")
    assert marker not in caplog.text and "HTTP 401" in caplog.text


def test_rate_limit_applies_to_polling_and_sends_without_extending_message_lifetime(monkeypatch):
    runner, telegram, _ = make_runner()
    attempts = []

    def limited(*args):
        attempts.append(args)
        raise TelegramError("rate limit", retry_after=2)

    monkeypatch.setattr(telegram, "get_updates", limited)
    monkeypatch.setattr(telegram, "send_message", limited)
    assert not runner.poll_once()
    assert not runner.send_once(Reply(ME, "expires soon"), time.monotonic() + 1)
    assert len(attempts) == 1 and runner.dropped == 1


def test_http_parser_requires_direct_private_messages(monkeypatch):
    tg = HttpTelegram("dummy")
    private = {"text": "/wake", "date": 1001, "chat": {"id": ME, "type": "private"},
               "from": {"id": ME, "is_bot": False}}
    monkeypatch.setattr(tg, "_call", lambda *args: {"result": [
        {"update_id": 1, "message": private},
        {"update_id": 2, "message": {**private, "chat": {"id": ME, "type": "group"}}},
        {"update_id": 3, "message": {**private, "from": {"id": FRIEND}}},
        {"update_id": 4, "message": {**private, "forward_origin": {"type": "user"}}},
        {"update_id": 5, "message": {**private, "via_bot": {"id": FRIEND}}},
        {"update_id": 6, "edited_message": private},
        {"update_id": 7, "message": {**private, "from": {"id": ME}}},
        {"update_id": 8, "message": {**private, "from": {"id": ME, "is_bot": True}}},
    ]})
    updates = tg.get_updates(None, 0)
    assert updates[0] == Update(1, ME, "/wake", 1001, "private")
    assert [update.update_id for update in updates] == list(range(1, 9))
    assert not any(update.text for update in updates[1:])
