"""Local evidence of completed sensor ticks from an in-process MQTT brain worker."""
from __future__ import annotations

import queue
import threading
from dataclasses import dataclass


@dataclass(frozen=True)
class Processed:
    bid: int
    seq: int
    missing: int
    sleep_reply: tuple[int, int] | None
    motor: bool


class SensorProgress:
    """Keep one completion record. Wake the simulator only for its currently awaited frame."""

    def __init__(self):
        self._lock = threading.Lock()
        self._frame: Processed | None = None
        self._waiter: tuple[int, int, queue.Queue] | None = None
        self.sleep_frames = 0

    def processed(self, sensor: dict, outputs: list[tuple[str, dict]], asleep: bool) -> None:
        bid, seq = sensor["bid"], sensor["seq"]
        sleep = next(((m["seq"], m["up"]) for name, m in outputs if name == "cmd/sleep"), None)
        motor = any(name == "cmd/motor" for name, _ in outputs)
        with self._lock:
            prior = self._frame
            missing = (prior.missing + ((seq - prior.seq) & 0xffffffff) - 1
                       if prior and prior.bid == bid else seq)
            self._frame = Processed(bid, seq, missing, sleep, motor)
            self.sleep_frames += asleep
            if self._waiter and self._waiter[:2] == (bid, seq):
                self._waiter[2].put(("sensor_processed",))
                self._waiter = None

    def arm(self, bid: int, seq: int, inbox: queue.Queue) -> None:
        with self._lock:
            self._waiter = (bid, seq, inbox)

    def disarm(self) -> None:
        with self._lock:
            self._waiter = None

    def frame(self, bid: int, seq: int) -> Processed | None:
        with self._lock:
            frame = self._frame
            return frame if frame and (frame.bid, frame.seq) == (bid, seq) else None
