"""Task 011 commissioning smoke only. Run from the repository root on Windows."""
from __future__ import annotations

import getpass
import logging
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path

from flybot_brain.bot.core import Bot, BotConfig
from flybot_brain.bot.runner import BotRunner, TOKEN_RE
from flybot_brain.bot.telegram import HttpTelegram
from flybot_brain.config import MqttSettings, load_config
from flybot_brain.core import Brain
from flybot_brain.link import BrainLink
from flybot_contract import Contract
from flybot_sim.config import MqttSettings as SimSettings, load_scenario
from flybot_sim.link import Link
from flybot_sim.runner import run_realtime
from flybot_sim.sim import Simulation

ROOT = Path(__file__).resolve().parents[2]
TOOLS = Path(r"D:\Tools\mosquitto")
HOST = "127.0.0.1"
EXPECTED = "Gyr0byteFlyBot_bot"


def pair(api):
    if api.username().casefold() != EXPECTED.casefold() or api.has_webhook():
        raise RuntimeError("Identity or webhook check failed")
    print("Verified @" + EXPECTED + " via getMe. No webhook.")
    marker = "flybot-" + secrets.token_hex(12)
    start = int(time.time())
    print("Send this once in your private bot chat within five minutes:", marker)
    if input("Type sent after sending it yourself: ").strip() != "sent":
        raise RuntimeError("Cancelled")
    matches = [u for u in api.get_updates(None, 0)
               if u.chat_type == "private" and u.chat_id > 0 and u.text == marker
               and start <= u.date <= time.time() + 5]
    if len(matches) != 1 or time.time() - start > 300:
        raise RuntimeError("No unique recent private match")
    return matches[0]


def start_broker(folder):
    proc = subprocess.Popen([TOOLS / "mosquitto.exe", "-c", "smoke.conf"], cwd=folder)
    try:
        proc.wait(timeout=0.7)
    except subprocess.TimeoutExpired:
        return proc
    raise RuntimeError("Broker startup failed")


def stop_broker(proc):
    if proc.poll() is None:
        proc.terminate()
        proc.wait(5)


def run(api, paired):
    with tempfile.TemporaryDirectory(dir=ROOT / ".tmp") as tmp, ExitStack() as cleanup:
        folder = Path(tmp)
        with socket.socket() as sock:
            sock.bind((HOST, 0))
            port = sock.getsockname()[1]
        passwords = {role: secrets.token_urlsafe(24) for role in ("sim", "bot", "brain")}
        passwd = folder / "passwd"
        passwd.write_text("".join(f"{k}:{v}\n" for k, v in passwords.items()), encoding="ascii", newline="\n")
        subprocess.run([TOOLS / "mosquitto_passwd.exe", "-U", passwd], check=True, capture_output=True)
        (folder / "smoke.conf").write_text(
            f"listener {port} {HOST}\nallow_anonymous false\npersistence false\npassword_file passwd\n"
            f"acl_file {(ROOT / 'infra/mosquitto/acl').as_posix()}\nlog_type error\n", encoding="ascii")
        broker = start_broker(folder)
        cleanup.callback(lambda: stop_broker(broker))
        contract = Contract()
        cfg = load_config()
        cfg.controller = "neural"
        cfg.sleep.auto = False
        brain = Brain(cfg, contract)
        worker = BrainLink(MqttSettings(HOST, port, "brain", passwords["brain"]), contract, brain)

        def observe(name, payload, retained):
            if name in ("cmd/mode", "reward", "brain/sleep", "cmd/sleep"):
                msg = contract.decode(name, payload)
                if msg.get("src") == "bot" or name == "cmd/sleep":
                    print("MQTT", name, {k: msg[k] for k in ("m", "r", "s") if k in msg}, flush=True)

        worker.taps.append(observe)
        link = Link(SimSettings(HOST, port, "sim", passwords["sim"]), contract, strict=True)
        bot = Bot(contract, BotConfig(frozenset({paired.chat_id})))
        runner = BotRunner(MqttSettings(HOST, port, "bot", passwords["bot"]), contract, bot, api,
                           poll_timeout_s=2)
        runner.offset = paired.update_id + 1
        cleanup.callback(worker.stop)
        cleanup.callback(link.stop)
        if not worker.start() or not link.start():
            raise RuntimeError("MQTT startup failed")
        sim = Simulation(load_scenario("default"), link, contract)
        stop = threading.Event()
        thread = threading.Thread(target=run_realtime, args=(sim, lambda _: stop.is_set()), daemon=True)
        thread.start()
        cleanup.callback(thread.join, 3)
        cleanup.callback(stop.set)
        cleanup.callback(runner.stop)
        runner.start()
        print("Commissioning smoke only. Local commands: state, down, up, offline, quit.")
        while thread.is_alive():
            action = input("> ").strip()
            if action == "quit":
                break
            if action == "down":
                stop_broker(broker)
            elif action == "up" and broker.poll() is not None:
                broker = start_broker(folder)
            elif action == "offline":
                worker.stop()
            print("MQTT", bot.connected, "poll failure", runner.poll_failed, "edge", sim.edge.state,
                  "asleep", brain.asleep, "ticks", brain.counters["ticks"], "path (m)", round(sim.robot.path_length, 4))
            print(bot.status_text())
        print("Final simulated state:", sim.edge.state)


def main():
    if not sys.stdin.isatty():
        raise RuntimeError("Use an interactive terminal")
    token = getpass.getpass("BotFather token (hidden): ").strip()
    if not TOKEN_RE.fullmatch(token):
        raise RuntimeError("Invalid token format")
    api = HttpTelegram(token)
    run(api, pair(api))


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    try:
        main()
    except (Exception, KeyboardInterrupt) as exc:
        sys.exit("Smoke stopped: " + type(exc).__name__)
