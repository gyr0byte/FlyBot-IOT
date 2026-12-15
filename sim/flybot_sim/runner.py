"""How the simulation clock relates to the wall clock (contract section 7.1).

run_realtime: simulated time follows the wall clock (live view, latency measurements).
run_lockstep: after each sensors message (seq n) wait for the cmd/motor with rs = n, then go on
              at once; no sleeping, so it runs as fast as the brain answers. Waits at most
              WAIT_MS of real time; after MAX_TIMEOUTS timeouts in a row it runs freely (no
              brain: the watchdog and fallback still work) until a cmd/motor arrives again.
              In free run it still listens PROBE_MS after each sensors message, so a brain that
              comes back is picked up within one or two steps instead of facing a backlog.

During sleep, wait for local brain-worker completion when available. Otherwise pace sleep
at wall-clock speed so silence still advances the edge watchdog without flooding the brain.
"""
from __future__ import annotations

import queue
import time
from typing import Callable

from .edge import BOOT, MODE_AUTO, SLEEP
from .sim import PHYSICS_MS, Simulation
from .sleep_sync import SensorProgress

WAIT_MS = 100        # interactive lockstep (contract 7.1 (5))
BATCH_WAIT_MS = 2000  # batch / experiment runs: a host stall must not change the result (7.1 (5))
MAX_TIMEOUTS = 3
PROBE_MS = 2.0   # free run: still listen this long after each sensors message


def trial_done(duration_s: float) -> Callable[[Simulation], bool]:
    """A trial ends when the robot reaches the source (after any training reward and its hold) or
    duration_s after boot."""
    return lambda sim: sim.finished(duration_s)


def run_realtime(sim: Simulation, done: Callable[[Simulation], bool] = lambda s: False,
                 on_frame: Callable[[], bool] | None = None, paused: Callable[[], bool] = lambda: False,
                 speed: float = 1.0) -> None:
    """on_frame() is called between batches of steps (about 60 times a second); return False to stop."""
    wall0, sim0 = time.perf_counter(), sim.t_ms
    while not done(sim):
        if paused():
            wall0, sim0 = time.perf_counter(), sim.t_ms       # don't catch up after a pause
        else:
            target = sim0 + (time.perf_counter() - wall0) * 1000.0 * speed
            while sim.t_ms < target and not done(sim):
                sim.step()
        if on_frame is not None:
            if on_frame() is False:
                return
        else:
            time.sleep(0.002)


class LockstepStats:
    def __init__(self):
        self.waits = 0
        self.matched = 0
        self.timeouts = 0
        self.free_run_entries = 0
        self.sleep_waits = 0
        self.sleep_sync_failures = 0
        self.sleep_paced_ms = 0
        self.boot_sync_waits = 0


def _receive(sim: Simulation, deadline: float) -> bool:
    remaining = deadline - time.perf_counter()
    if remaining <= 0:
        return False
    try:
        item = sim.link.inbox.get(timeout=remaining)
    except queue.Empty:
        return False
    sim.handle(item)
    return True


def wait_processed(sim: Simulation, progress: SensorProgress, seq: int, wait_ms: int,
                   *, sleep: bool = False) -> bool:
    """Wait for the exact boot/frame and any sleep control it emitted over MQTT."""
    deadline = time.perf_counter() + wait_ms / 1000.0
    progress.arm(sim.bid, seq, sim.link.inbox)
    try:
        while sim.link.connected:
            if sleep and sim.edge.mode != MODE_AUTO:
                return True                     # manual and e-stop terminate sleep immediately
            frame = progress.frame(sim.bid, seq)
            if frame:
                if frame.missing:
                    return False
                if not sleep or frame.sleep_reply is None or frame.sleep_reply == sim.last_sleep_reply:
                    # A wake on this tick also emits the first motor reply. Honour it at the
                    # same simulated instant, as awake lockstep would with the edge awake.
                    if not sleep or not frame.motor or not sim.expect_command() or sim.last_motor_reply == seq:
                        return True
            if not _receive(sim, deadline):
                break
        return False
    finally:
        progress.disarm()


def run_lockstep(sim: Simulation, done: Callable[[Simulation], bool],
                 wait_ms: int = WAIT_MS, max_timeouts: int = MAX_TIMEOUTS,
                 probe_ms: float = PROBE_MS, *, sleep_progress: SensorProgress | None = None) -> LockstepStats:
    """Free run is not unpaced: after each sensors message it still listens for probe_ms, so
    sim time cannot race thousands of ms ahead of a brain that starts answering again."""
    st = LockstepStats()
    in_row = 0
    free_run = False
    cmds_at_free_run = 0
    pace_from: tuple[int, float] | None = None

    def sync(seq: int, *, sleep: bool) -> None:
        nonlocal sleep_progress
        if sleep_progress is None:
            return
        if sleep:
            st.sleep_waits += 1
        else:
            st.boot_sync_waits += 1
        if not wait_processed(sim, sleep_progress, seq, wait_ms, sleep=sleep):
            st.sleep_sync_failures += 1
            sleep_progress = None                  # keep the edge running, at 1x while asleep

    def pace_sleep() -> None:
        nonlocal pace_from
        if sim.edge.state != SLEEP:
            pace_from = None
        elif sleep_progress is None or not sim.link.connected:
            if pace_from is None:
                pace_from = (sim.up - PHYSICS_MS, time.perf_counter())
            up, wall = pace_from
            deadline = wall + (sim.up - up) / 1000.0
            st.sleep_paced_ms += PHYSICS_MS
            while sim.edge.state == SLEEP and _receive(sim, deadline):
                pass

    while not done(sim):
        seq = sim.step()
        if free_run and sim.m.motor_cmds > cmds_at_free_run:
            free_run, in_row = False, 0                       # a brain is answering again
        if seq is not None and sim.edge.state == SLEEP:
            sync(seq, sleep=True)
            pace_sleep()
            continue
        pace_sleep()
        if seq is not None and sim.edge.state == BOOT:
            sync(seq, sleep=False)
        if seq is None or not sim.expect_command():
            continue
        st.waits += 1
        deadline = time.perf_counter() + (probe_ms if free_run else wait_ms) / 1000.0
        matched = False
        # An inbound sleep or mode command can end the expectation during the wait.
        while not matched and sim.expect_command():
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            try:
                item = sim.link.inbox.get(timeout=remaining)
            except queue.Empty:
                break
            sim.handle(item)
            matched = item[0] == "msg" and item[1] == "cmd/motor" and not item[3] and (
                item[2]["bid"], item[2]["rs"]) == (sim.bid, seq)
        if matched:
            st.matched += 1
            in_row = 0
            free_run = False
        elif not free_run and sim.expect_command():
            st.timeouts += 1
            in_row += 1
            if in_row >= max_timeouts:
                free_run = True
                cmds_at_free_run = sim.m.motor_cmds
                st.free_run_entries += 1
        if sim.edge.state == SLEEP:
            sync(seq, sleep=True)
            pace_sleep()
    return st
