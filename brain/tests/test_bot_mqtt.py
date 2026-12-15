"""Loopback-only integration against an isolated, nonpersistent native Mosquitto process."""
from __future__ import annotations

import os
import socket
import subprocess
import threading
import time
from dataclasses import replace
from pathlib import Path

import paho.mqtt.client as mqtt
import pytest

from flybot_brain.bot.core import Bot, BotConfig, Publish
from flybot_brain.bot.runner import BotRunner, Pending
from flybot_brain.bot.telegram import FakeTelegram, TelegramError
from flybot_brain.config import MqttSettings, load_config
from flybot_brain.core import Brain
from flybot_brain.link import BrainLink
from flybot_contract import Contract, Outbox

pytestmark = pytest.mark.broker
REPO = Path(__file__).resolve().parents[2]
CHAT = 100


def wait_for(predicate, timeout=8):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.02)
    assert predicate(), "timed out waiting for local MQTT state"


class InterruptibleTelegram(FakeTelegram):
    down = False

    def get_updates(self, offset, timeout_s):
        if self.down:
            raise TelegramError("test poll failure")
        return super().get_updates(offset, timeout_s)

    def send_message(self, chat_id, text):
        if self.down:
            raise TelegramError("test send failure")
        return super().send_message(chat_id, text)


def test_native_bot_brain_and_simulator(tmp_path, monkeypatch):
    binary = os.environ.get("FLYBOT_TEST_MOSQUITTO")
    if not binary:
        pytest.skip("set FLYBOT_TEST_MOSQUITTO to the native Mosquitto executable")
    monkeypatch.syspath_prepend(str(REPO / "sim"))
    from flybot_sim.config import MqttSettings as SimSettings, load_scenario
    from flybot_sim.link import Link
    from flybot_sim.runner import run_realtime
    from flybot_sim.sim import Simulation

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    conf = tmp_path / "mosquitto.conf"
    conf.write_text(f"listener {port} 127.0.0.1\nallow_anonymous false\npersistence false\n"
                    "password_file .local/mosquitto/passwd\nacl_file infra/mosquitto/acl\nlog_type error\n",
                    encoding="ascii")

    def listening():
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=.1):
                return True
        except OSError:
            return False

    log = (tmp_path / "broker.log").open("wb")
    broker = None

    def start_broker():
        return subprocess.Popen([binary, "-c", str(conf)], cwd=REPO, stdout=log, stderr=subprocess.STDOUT)

    contract = Contract()
    cfg = load_config()
    cfg.controller = "neural"
    cfg.sleep.auto = False
    brain = Brain(cfg, contract)
    brain_link = BrainLink(replace(MqttSettings.from_env(), host="127.0.0.1", port=port), contract, brain)
    rewards = []
    original = brain.ctrl.on_reward

    def reward(sign, robot_ms):
        rewards.append(sign)
        original(sign, robot_ms)

    brain.ctrl.on_reward = reward
    link = Link(replace(SimSettings.from_env(), host="127.0.0.1", port=port), contract, strict=True)
    telegram = InterruptibleTelegram()
    bot = Bot(contract, BotConfig(frozenset({CHAT})))
    runner = BotRunner(replace(MqttSettings.from_env(user_key="BOT"), host="127.0.0.1", port=port),
                       contract, bot, telegram, backoff_s=(.05, .3))
    stop = threading.Event()
    sim_thread = None

    def command(text, expected, date=None, chat=CHAT):
        before = len(telegram.sent)
        if date is None:
            wait_for(lambda: int(time.time()) > max(runner.controls_after, runner.connected_after or 0))
        telegram.say(chat, text, date=date)
        wait_for(lambda: any(wanted == chat and expected in reply
                             for wanted, reply in telegram.sent[before:]))

    def dashboard_mode(dashboard, out, mode):
        if mode != "estop":
            first = sim.last_sensors_seq
            wait_for(lambda: sim.last_sensors_seq != first and sim._current_sensor(sim.last_sensors_seq, sim.t_ms))
        msg = out.build("cmd/mode", int(time.monotonic() * 1000) % 2**32, m=mode,
                        bid=sim.bid if mode != "estop" else 0, rs=sim.last_sensors_seq if mode != "estop" else 0,
                        src="dash-123abc")
        info = dashboard.publish(contract.topic("cmd/mode"), contract.encode("cmd/mode", msg), qos=1, retain=True)
        info.wait_for_publish(timeout=3)
        assert info.is_published()

    dashboard = None
    try:
        broker = start_broker()
        wait_for(listening)
        runner.start()
        wait_for(lambda: bot.connected)
        assert brain_link.start() and link.start()
        sim = Simulation(load_scenario("default"), link, contract)
        sim_thread = threading.Thread(target=run_realtime, args=(sim, lambda _: stop.is_set()), daemon=True)
        sim_thread.start()
        wait_for(lambda: sim.edge.state == "cloud" and bot.brain_online and bot.robot_online, 15)
        command("/status", "reported mode auto")
        command("/learned", "Nothing learned")
        command("/good", "acknowledged")
        command("/bad", "acknowledged")
        wait_for(lambda: rewards == [1, -1])
        command("/sleep", "acknowledged")
        wait_for(lambda: brain.asleep and sim.edge.state == "sleep")
        command("/wake", "acknowledged")
        wait_for(lambda: not brain.asleep and sim.edge.state == "cloud")
        command("/stop", "acknowledged")
        wait_for(lambda: sim.edge.state == "estop" and bot.mode_src == "bot")
        command("/resume", "dashboard")
        assert sim.edge.state == "estop"

        settings = MqttSettings.from_env(user_key="DASHBOARD")
        dashboard = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        dashboard.username_pw_set(settings.user, settings.password)
        assert dashboard.connect("127.0.0.1", port) == mqtt.MQTT_ERR_SUCCESS
        dashboard.loop_start()
        dashboard_out = Outbox(contract)
        dashboard_mode(dashboard, dashboard_out, "estop")
        wait_for(lambda: bot.mode_src == "dash-123abc")
        command("/stop", "dashboard")
        command("/resume", "dashboard")
        assert bot.mode_src == "dash-123abc" and sim.edge.state == "estop"
        dashboard_mode(dashboard, dashboard_out, "auto")
        wait_for(lambda: sim.edge.state == "cloud")

        # The same current sequence with a different boot must never drive.
        dashboard_mode(dashboard, dashboard_out, "manual")
        wait_for(lambda: sim.edge.state == "manual")
        first = sim.last_sensors_seq
        wait_for(lambda: sim.last_sensors_seq != first and sim._current_sensor(sim.last_sensors_seq, sim.t_ms))

        def drive(bid, value):
            payload = dashboard_out.build("cmd/manual", sim.t_ms, l=value, r=value, ttl=300,
                                          bid=bid, rs=sim.last_sensors_seq if bid else 0, src="dash-123abc")
            dashboard.publish(contract.topic("cmd/manual"), contract.encode("cmd/manual", payload)).wait_for_publish(2)

        rejected = sim.rejected_movement
        drive(sim.bid % 0xffffffff + 1, .5)
        wait_for(lambda: sim.rejected_movement > rejected)
        assert sim.edge.manual_cmd is None
        drive(sim.bid, .3)
        wait_for(lambda: sim.edge.manual_cmd is not None)
        drive(0, 0)
        wait_for(lambda: sim.edge.manual_cmd is None)
        first = sim.last_sensors_seq
        wait_for(lambda: sim.last_sensors_seq != first)
        dashboard_mode(dashboard, dashboard_out, "auto")
        wait_for(lambda: sim.edge.state == "cloud")

        # Test the broker's negative PUBACK through the runner's normal publication path.
        motor = Outbox(contract).build("cmd/manual", 1, l=0, r=0, ttl=150, bid=0, rs=0, src="dash-123abc")
        with runner._lock:
            request = runner.pending = Pending(Publish("cmd/manual", motor, 1, False), time.monotonic() + 3)
        assert request.done.wait(4) and "rejected" in request.result

        telegram.down = True
        runner._enqueue(bot.on_text(CHAT, "/help")[0][0])
        initial_ticks = brain.counters["ticks"]
        wait_for(lambda: runner.poll_failed and brain.counters["ticks"] > initial_ticks + 15)
        telegram.down = False
        wait_for(lambda: not runner.poll_failed)

        stopped_at = int(time.time())
        broker.terminate()
        broker.wait(5)
        wait_for(lambda: not bot.connected)
        command("/status", "MQTT unavailable")
        command("/bad", "No command submitted")
        broker = start_broker()
        wait_for(listening)
        wait_for(lambda: bot.connected and bot.robot_online and bot.brain_online, 20)
        command("/good", "Expired control", date=stopped_at)
        assert rewards == [1, -1]
        command("/good", "acknowledged")
        wait_for(lambda: rewards == [1, -1, 1])
        brain_link.stop()
        wait_for(lambda: any("Brain went offline" in text for _, text in telegram.sent), 12)
        command("/status", "Brain: offline")
    finally:
        runner.stop()
        stop.set()
        if sim_thread:
            sim_thread.join(3)
        if dashboard:
            dashboard.disconnect()
            dashboard.loop_stop()
        link.stop()
        brain_link.stop()
        if broker is not None and broker.poll() is None:
            broker.terminate()
            broker.wait(5)
        log.close()
