"""Telegram bot logic (Phase 10), independent of MQTT and of Telegram's transport.

Feed it MQTT messages (`on_mqtt`) and chat messages (`on_text`); it returns what to send:
`Reply(chat_id, text)` and `Publish(name, msg, qos, retain)` items. The runner does the I/O.

What the `bot` MQTT user may do (contract section 4): read status, events, cmd/mode, brain/status,
brain/state; publish cmd/mode (retained), reward (src "bot") and brain/sleep (src "bot").
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

from flybot_contract import Contract, Outbox

SUBSCRIBE = ("status", "events", "cmd/mode", "brain/status", "brain/state")
QOS = {"cmd/mode": 1, "reward": 1, "brain/sleep": 1}
RETAIN = {"cmd/mode"}

HELP = ("FlyBot commands:\n/status – state, hunger, fear, battery, uptime\n/good, /bad – reward or punish\n"
        "/sleep, /wake – ask the brain to sleep or wake\n/stop – request emergency stop\n/resume – where to clear an e-stop\n"
        "/learned – what it has learned")
CONTROL = frozenset({"/good", "/bad", "/sleep", "/wake", "/stop", "/resume"})
HEARTBEAT_MAX_S = 25
STATE_MAX_S = 3


def command(text: str) -> str:
    words = text.split()
    if not words:
        return ""
    name, separator, target = words[0].partition("@")
    if separator and not re.fullmatch(r"[A-Za-z0-9_]+", target):
        return ""
    name = name.lower()
    return "" if name in CONTROL and len(words) != 1 else name


@dataclass
class Reply:
    chat_id: int
    text: str


@dataclass
class Publish:
    name: str
    msg: dict
    qos: int
    retain: bool


@dataclass
class BotConfig:
    allowed_chats: frozenset[int]
    low_battery_v: float = 6.8
    escape_window_s: float = 60.0      # at most one escape alert per window; later ones are counted
    lag_alert: int = 40                # brain/status lag above this: alert (once, until it recovers)
    learned_level: float = 0.5         # |preference| above this: "learned" alert (once per cue and sign)
    learned_rearm: float = 0.25        # ... re-armed when it falls below this


CUES = {"lt": "the light", "odr": "the odour"}


class Bot:
    def __init__(self, contract: Contract, cfg: BotConfig, clock=time.monotonic):
        self.contract = contract
        self.cfg = cfg
        self.clock = clock
        self.t0 = clock()
        self.outbox = Outbox(contract)
        self.status: dict | None = None
        self.brain_status: dict | None = None
        self.brain_state: dict | None = None
        self.mode: str | None = None
        self.mode_src: str | None = None
        self.mode_valid = True
        self.connected = False
        self.received: dict[str, float] = {}
        self.robot_online: bool | None = None
        self.brain_online: bool | None = None
        self.lagging = False
        self.escape_window_start: float | None = None
        self.escapes_suppressed = 0
        self.learned: dict[str, int] = {}        # cue -> sign already announced (+1 / -1)

    # ------------------------------------------------------------------ helpers

    def _up(self) -> int:
        return int((self.clock() - self.t0) * 1000)

    def _publish(self, name: str, **fields) -> Publish:
        if name in ("reward", "brain/sleep", "cmd/mode"):
            fields["src"] = "bot"
        return Publish(name, self.outbox.build(name, self._up(), **fields), QOS[name], name in RETAIN)

    def _alert(self, text: str) -> list[Reply]:
        return [Reply(c, text) for c in sorted(self.cfg.allowed_chats)]

    def disconnected(self) -> None:
        self.connected = False
        self.received.clear()
        self.status = self.brain_status = self.brain_state = None
        self.mode = self.mode_src = None
        self.mode_valid = True
        self.robot_online = self.brain_online = None
        self.lagging = False

    def fresh(self, name: str, max_age: float = HEARTBEAT_MAX_S) -> bool:
        stamp = self.received.get(name)
        return self.connected and stamp is not None and self.clock() - stamp <= max_age

    def brain_command_refusal(self) -> str | None:
        if not (self.fresh("brain/status") and self.brain_online and self.fresh("status") and self.robot_online):
            return "Robot or brain telemetry is unavailable or stale. No command submitted."
        return None

    def stop_refusal(self) -> str | None:
        if self.mode == "estop":
            return ("🛑 A dashboard e-stop is recorded. Clear it from the dashboard."
                    if self.mode_src != "bot" else "🛑 A Telegram e-stop is already recorded. Check the dashboard.")
        if (not self.fresh("status") or not self.robot_online or not self.mode_valid
                or self.status["m"] == "estop"
                or (self.mode is not None and self.mode != self.status["m"])):
            return "Robot mode or ownership is unconfirmed. Use the dashboard or the local stop."
        return None

    # ------------------------------------------------------------------ MQTT in

    def on_mqtt(self, name: str, msg: dict, retained: bool = False) -> list[Reply]:
        out: list[Reply] = []
        if not retained and name in ("status", "brain/status", "brain/state"):
            self.received[name] = self.clock()
        if name == "status":
            self.status = msg
            if retained and msg["st"] != "offline":
                return out                         # a saved online snapshot is no heartbeat
            online = msg["st"] != "offline"
            if self.robot_online is not None and online != self.robot_online:
                out += self._alert("🟢 Robot is back online." if online else "🔴 Robot went offline.")
            self.robot_online = online
        elif name == "brain/status":
            self.brain_status = msg
            if retained and msg["st"] == "online":
                return out
            online = msg["st"] == "online"
            if self.brain_online is not None and online != self.brain_online:
                out += self._alert("🧠 Brain is back online." if online else "⚠️ Brain went offline.")
            self.brain_online = online
            lag = msg.get("lag")
            if online and lag is not None:
                if lag > self.cfg.lag_alert and not self.lagging:
                    self.lagging = True
                    out += self._alert(f"🐢 Brain is falling behind: {lag} messages waiting.")
                elif lag <= self.cfg.lag_alert and self.lagging:
                    self.lagging = False
                    out += self._alert("✅ Brain has caught up.")
        elif name == "cmd/mode":
            self.mode, self.mode_src = msg["m"], msg.get("src")
            self.mode_valid = True
        elif name == "brain/state":
            self.brain_state = msg
            out += self._check_learned(msg.get("pref") or {})
        elif name == "events":
            out += self._event(msg)
        return out

    def _event(self, msg: dict) -> list[Reply]:
        e = msg["e"]
        if e == "low_battery":
            return self._alert(f"🪫 Battery {'cut-off reached, motors off' if msg['cut'] else 'low'}: {msg['bat']:.2f} V.")
        if e == "fallback_on":
            return self._alert(f"⚠️ Robot is in fallback ({msg['why'].replace('_', ' ')}): driving on its own sensors.")
        if e == "fallback_off":
            return self._alert(f"✅ Fallback ended after {msg['dur'] / 1000:.0f} s.")
        if e == "escape" and msg.get("resp", 1.0) > 0:
            now = self.clock()
            if self.escape_window_start is None or now - self.escape_window_start >= self.cfg.escape_window_s:
                extra = f" (+{self.escapes_suppressed} more since the last alert)" if self.escapes_suppressed else ""
                self.escape_window_start, self.escapes_suppressed = now, 0
                return self._alert(f"💨 Escape! Something loomed at {msg['d']:.0f} cm.{extra}")
            self.escapes_suppressed += 1
        return []

    def _check_learned(self, pref: dict) -> list[Reply]:
        out = []
        for cue, v in pref.items():
            if cue not in CUES or v is None:
                continue
            sign = 1 if v > 0 else -1
            if abs(v) >= self.cfg.learned_level and self.learned.get(cue) != sign:
                self.learned[cue] = sign
                out += self._alert(f"🎓 Learned: {CUES[cue]} = {'good' if sign > 0 else 'bad'} ({v:+.2f}).")
            elif abs(v) < self.cfg.learned_rearm:
                self.learned.pop(cue, None)
        return out

    # ------------------------------------------------------------------ chat in

    def on_text(self, chat_id: int, text: str) -> tuple[list[Reply], list[Publish]]:
        if chat_id not in self.cfg.allowed_chats:
            return [], []                                   # ignore strangers silently
        cmd = command(text)
        if cmd in ("/start", "/help"):
            return [Reply(chat_id, HELP)], []
        if cmd == "/status":
            return [Reply(chat_id, self.status_text())], []
        if cmd == "/learned":
            return [Reply(chat_id, self.learned_text())], []
        if cmd == "/resume":
            return [Reply(chat_id, "⛔ Verify the stop and resume from the dashboard. Telegram cannot safely clear it.")], []
        if cmd in CONTROL and not self.connected:
            return [Reply(chat_id, "MQTT is unavailable. No command submitted.")], []
        if cmd == "/stop":
            refusal = self.stop_refusal()
            if refusal:
                return [Reply(chat_id, refusal)], []
            return [], [self._publish("cmd/mode", m="estop", bid=0, rs=0)]
        if cmd in CONTROL and (refusal := self.brain_command_refusal()):
            return [Reply(chat_id, refusal)], []
        if cmd in ("/good", "/bad"):
            r = 1 if cmd == "/good" else -1
            return [], [self._publish("reward", r=r)]
        if cmd in ("/sleep", "/wake"):
            return [], [self._publish("brain/sleep", s=cmd == "/sleep")]
        return [Reply(chat_id, "Unknown command.\n" + HELP)], []

    def status_text(self) -> str:
        if not self.connected:
            return "MQTT unavailable. Robot and brain state are unknown."
        st, bs, s = self.status or {}, self.brain_status or {}, self.brain_state or {}
        lines = []
        if self.fresh("status") and self.robot_online:
            up = st.get("up", 0) / 1000
            lines.append(f"Robot: {st.get('st')} · reported mode {st.get('m', '?')} · battery {st.get('bat', '?')} V · "
                         f"Wi-Fi {st.get('rssi', '?')} dBm · up {int(up // 3600)}h{int(up % 3600 // 60):02d}m")
            if not self.mode_valid or (self.mode and self.mode != st.get("m")):
                lines.append("Mode or ownership unconfirmed. Check the dashboard.")
        else:
            lines.append("Robot: offline" if self.robot_online is False else "Robot: status unavailable or stale")
        if self.fresh("brain/status") and self.brain_online:
            lines.append(f"Brain: {bs.get('ctrl')} · sensors {bs.get('sens')} · lag {bs.get('lag', 0)}")
        else:
            lines.append("Brain: offline" if self.brain_online is False else "Brain: status unavailable or stale")
        if self.brain_online and self.fresh("brain/status") and self.fresh("brain/state", STATE_MAX_S) and s:
            lines.append(f"Decision: {s.get('dec')} ({', '.join(s.get('why') or []) or '–'})")
            lines.append(f"Hunger {s.get('hun', 0):.2f} · fear {s.get('fear', 0):.2f} · habituation {s.get('hab', 0):.2f}"
                         + (" · asleep" if s.get("slp") else ""))
            if s.get("les"):
                lines.append(f"Lesions: {', '.join(s['les'])}")
        return "\n".join(lines)

    def learned_text(self) -> str:
        if not (self.brain_online and self.fresh("brain/status") and self.fresh("brain/state", STATE_MAX_S)):
            return "Current learned preferences are unavailable."
        pref = (self.brain_state or {}).get("pref") or {}
        if not pref:
            return "Nothing learned yet (or the brain is not running the neural controller)."
        def word(v):
            return "good" if v >= 0.5 else "bad" if v <= -0.5 else "slightly good" if v > 0.15 else \
                "slightly bad" if v < -0.15 else "neutral"
        return "Learned preferences:\n" + "\n".join(
            f"{CUES.get(k, k)}: {word(v)} ({v:+.2f})" for k, v in pref.items() if v is not None)
