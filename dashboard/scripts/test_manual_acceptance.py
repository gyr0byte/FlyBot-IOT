"""Adversarial observations for the manual-drive smoke oracle."""
import unittest

from manual_acceptance import audit, drive


class ManualAuditTest(unittest.TestCase):
    def setUp(self):
        self.frame = dict(seq=1409, bid=7, up=70450, d=61.5)
        self.msg = dict(src="dash-abcdef", seq=4, bid=7, rs=1409, l=-.7, r=-.7, ttl=300)
        self.arrival = dict(kind="arrival", topic="cmd/manual", msg=self.msg, robot_ms=70485,
                            sensor_ms=70450, sensor_seq=1409, context=70480, mode="manual", state="manual",
                            range_valid=False, connected=True, ready=True, retained=False, bid=7)
        self.decision = dict(kind="denied", msg=self.msg, robot_ms=70485, output=[0, 0], allowed=False)
        self.tick = dict(kind="tick", robot_ms=70485, allowed=False, output=[0, 0])
        self.events = [dict(kind="echo", robot_ms=70440, raw=62, distance=61.5),
                       dict(kind="echo", robot_ms=70480, raw=None, distance=None),
                       self.arrival, self.decision, self.tick]

    def verify(self, nominal=False):
        audit(self.events, [self.msg], [self.frame], nominal)

    def test_between_frames_loss_is_only_valid_in_default(self):
        self.verify()
        with self.assertRaises(ValueError):
            self.verify(True)

    def test_no_echo_evidence(self):
        del self.events[1]
        with self.assertRaises(ValueError):
            self.verify()

    def test_unrelated_context(self):
        self.arrival["context"] -= 5
        with self.assertRaises(ValueError):
            self.verify()

    def test_valid_demand_incorrectly_denied(self):
        self.events.pop(1)
        self.arrival.update(range_valid=True, context=70400)
        with self.assertRaises(ValueError):
            self.verify()

    def test_unsafe_acceptance(self):
        self.decision.update(kind="manual", expires=70785)
        with self.assertRaises(ValueError):
            self.verify()

    def test_applied_output_after_denial(self):
        self.tick["output"] = [.1, .1]
        with self.assertRaises(ValueError):
            self.verify()

    def test_duplicate_arrival(self):
        self.events.insert(3, self.arrival)
        with self.assertRaises(ValueError):
            self.verify()

    def test_lost_message(self):
        self.events.clear()
        with self.assertRaises(ValueError):
            self.verify()

    def test_payload_substitution(self):
        self.arrival["msg"] = dict(self.msg, l=.7)
        with self.assertRaises(ValueError):
            self.verify()

class NominalLimitsTest(unittest.TestCase):
    def setUp(self):
        self.events, self.frames, self.published = [], [], []
        self.report = dict(driveSender="dash-abcdef", motion=[], lossAt=1850)
        for t in range(0, 2101, 5):
            if t % 40 == 0:
                self.events.append(dict(kind="echo", robot_ms=t, raw=100, distance=100))
            if t < 100:
                continue
            if t <= 1800 and t % 100 == 0:
                seq = len(self.published)
                msg = dict(src=self.report["driveSender"], seq=seq, bid=7, rs=seq, l=.4, r=.4, ttl=300)
                self.published.append(msg)
                self.frames.append(dict(bid=7, seq=seq, up=t-10, d=100))
                self.report["motion"].append(dict(src=msg["src"], seq=seq, at=t-5, status=202))
                self.events.append(dict(kind="arrival", topic="cmd/manual", msg=msg, robot_ms=t, wall_ms=t,
                                        sensor_ms=t-10, sensor_seq=seq, context=20, state="manual", mode="manual",
                                        range_valid=True, connected=True, ready=True, retained=False, bid=7))
                self.events.append(dict(kind="manual", msg=msg, robot_ms=t, expires=t+300))
            self.events.append(dict(kind="tick", robot_ms=t, wall_ms=t, allowed=t < 2100,
                                    output=[.4, .4] if t < 2100 else [0, 0], mode="manual", connected=True,
                                    active=[msg["src"], seq], context=20))
        self.events.append(dict(kind="ttl", robot_ms=2100, expired_ms=2100, msg=msg, allowed=False,
                                target=[0, 0], output=[0, 0]))

    def verify(self):
        drive(self.events, self.published, self.frames, self.report, True)

    def test_default_loss_recovery_and_fresh_rearm(self):
        # Echo loss after the fourth frame but before its command. The
        # next frame is issued after recovery. Keep all 18 publications.
        for e in self.events:
            t = e["robot_ms"]
            if e["kind"] == "echo" and t == 400:
                e.update(raw=None, distance=None)
            if e["kind"] == "arrival" and t == 400:
                e.update(context=400, range_valid=False, robot_ms=405, wall_ms=405)
            if e["kind"] == "manual" and t == 400:
                e.update(kind="denied", robot_ms=405, allowed=False, output=[0, 0])
            if e["kind"] == "tick" and 400 <= t < 500:
                e.update(active=None, allowed=False, output=[0, 0])
            if "context" in e and t >= 440:
                e["context"] = 440
        self.events.sort(key=lambda e: e["robot_ms"])
        echo = next(e for e in self.events if e["kind"] == "echo" and e["robot_ms"] == 400)
        self.events.insert(self.events.index(echo)+1, dict(kind="context", robot_ms=400))
        detail, loss = drive(self.events, self.published, self.frames, self.report, False)
        self.assertIn("17/18 accepted", detail)
        self.assertEqual(loss, "TTL")
        with self.assertRaises(ValueError):
            self.verify()

    def test_exact_minimum(self):
        self.verify()

    def test_latency_at_limit(self):
        self.report["motion"][0]["at"] = 100 - 225
        with self.assertRaises(ValueError):
            self.verify()

    def test_wrong_cadence(self):
        for i, request in enumerate(self.report["motion"]):
            request["at"] = 95 + i * 84
        with self.assertRaises(ValueError):
            self.verify()

    def test_missing_request(self):
        self.report["motion"].pop()
        with self.assertRaises(ValueError):
            self.verify()

    def test_nonzero_target_at_expiry(self):
        self.events[-1]["target"] = [.4, .4]
        with self.assertRaises(ValueError):
            self.verify()

    def test_missing_output_sample(self):
        del self.events[-3]
        with self.assertRaises(KeyError):
            self.verify()
