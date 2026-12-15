// Hand-written unit tests for the hardware-independent firmware code (run on the PC: pio test -e native).
// The bit-exact comparison with the Python reference is in test_crosscheck.
#include <unity.h>

#include <cmath>
#include <cstdio>
#include <cstring>

#include "edge.h"
#include "runtime.h"
#include "actuator_gate.h"
#include "py_compat.h"
#include "sensing.h"
#include "streams.h"

using namespace flybot;

// ---------------------------------------------------------------------------- helpers

struct Rng {
    double values[64];
    int n = 0, i = 0;
};
static double rng_next(void* ctx) {
    Rng* r = static_cast<Rng*>(ctx);
    return r->n ? r->values[r->i++ % r->n] : 0.25;
}

struct Rig {
    EdgeConfig cfg;
    Rng rng;
    Edge edge;
    int64_t t = 0;
    uint32_t motor_seq = 0;
    int64_t next_echo = 0;
    double static_distance = 140;
    Rig() : edge(cfg, rng_next, &rng) {}
    Rig(const EdgeConfig& c) : cfg(c), edge(cfg, rng_next, &rng) {}
    Wheels run_until(int64_t until) {
        Wheels w{0, 0};
        for (; t <= until; t += 5) {
            if (t >= next_echo) {
                edge.on_distance(static_distance, static_distance, t);
                next_echo = t + 100;
            }
            w = edge.update(t);
        }
        t -= 5;
        return w;
    }
    void motor(double l, double r, int64_t ttl = 300) {
        CmdMotor m{motor_seq++, 1000 + motor_seq * 50, l, r, ttl, motor_seq};
        edge.on_motor(m, t);
    }
    void mode(Mode m, bool retained = false, const char* src = "dash-3fa2c1", uint32_t seq = 1) {
        CmdMode msg{seq, 5000, m, {}};
        std::strcpy(msg.src, src);
        edge.on_mode(msg, t, retained);
    }
    void boot_to_cloud() {
        edge.set_odour_ready(true);
        edge.on_link(true, t);
        mode(Mode::Auto, true);
        t += 5;
        edge.on_distance(static_distance, static_distance, t);
        edge.update(t);
    }
    int count_events(EventType type) {
        int n = 0;
        EdgeEvent ev;
        while (edge.pop_event(ev)) n += ev.type == type;
        return n;
    }
};

static EdgeConfig fast_cfg() {
    EdgeConfig c;
    c.odour_warmup_ms = 5000;  // the simulator's value
    return c;
}

// ---------------------------------------------------------------------------- Python arithmetic

void test_py_round_matches_python() {
    // Values checked with CPython 3.12: round(x, n).
    TEST_ASSERT_EQUAL_DOUBLE(0.12, py_round(0.125, 2));   // exact tie -> even
    TEST_ASSERT_EQUAL_DOUBLE(0.38, py_round(0.375, 2));   // exact tie -> even
    TEST_ASSERT_EQUAL_DOUBLE(2.67, py_round(2.675, 2));   // 2.675 is 2.67499999... in binary
    TEST_ASSERT_EQUAL_DOUBLE(1.0, py_round(1.005, 2));    // 1.00499999...
    TEST_ASSERT_EQUAL_DOUBLE(-0.12, py_round(-0.125, 2));
    TEST_ASSERT_EQUAL_DOUBLE(0.3, py_round(0.25 + 0.05, 1));
    TEST_ASSERT_EQUAL_DOUBLE(38.5, py_round(38.45000000000001, 1));
    TEST_ASSERT_TRUE(std::signbit(py_round(-0.001, 2)));  // -0.0, as Python
    TEST_ASSERT_EQUAL_DOUBLE(0.0, py_round_int(0.5));
    TEST_ASSERT_EQUAL_DOUBLE(2.0, py_round_int(1.5));
    TEST_ASSERT_EQUAL_DOUBLE(2.0, py_round_int(2.5));
    TEST_ASSERT_EQUAL_DOUBLE(-2.0, py_round_int(-2.5));
    TEST_ASSERT_EQUAL_DOUBLE(328.0, py_round_int(400 * 0.82));
}

void test_neumaier_sum_matches_python_312() {
    NeumaierSum s;
    for (int i = 0; i < 10; ++i) s.add(0.1);
    TEST_ASSERT_TRUE(s.result() == 1.0);  // Python 3.12: sum([0.1] * 10) == 1.0 (naive: 0.9999999999999999)
}

// ---------------------------------------------------------------------------- streams (contract section 6)

void test_streams_duplicates_loss_wrap_reboot_idle() {
    StreamTracker st(600000);
    StreamKey k = StreamKey::of(Topic::CmdMotor);
    TEST_ASSERT_TRUE(st.accept(k, 5, 100, 0));          // new sender: any seq
    TEST_ASSERT_FALSE(st.accept(k, 5, 150, 10));        // duplicate
    TEST_ASSERT_FALSE(st.accept(k, 4, 160, 20));        // late
    TEST_ASSERT_TRUE(st.accept(k, 8, 170, 30));         // 2 lost
    TEST_ASSERT_EQUAL_UINT64(2, st.lost);
    TEST_ASSERT_EQUAL_UINT64(2, st.dropped);
    TEST_ASSERT_TRUE(st.accept(k, 0, 50, 40));          // up went down: restart, no loss
    TEST_ASSERT_EQUAL_UINT64(1, st.restarts);
    StreamKey w = StreamKey::of(Topic::CmdSleep);
    TEST_ASSERT_TRUE(st.accept(w, 4294967295u, 10, 0));
    TEST_ASSERT_TRUE(st.accept(w, 0, 20, 1));           // wrap = +1
    TEST_ASSERT_EQUAL_UINT64(2, st.lost);
    StreamKey a = StreamKey::of(Topic::CmdMode, "dash-aaaaaa"), b = StreamKey::of(Topic::CmdMode, "bot");
    TEST_ASSERT_TRUE(st.accept(a, 10, 10, 0));
    TEST_ASSERT_TRUE(st.accept(b, 3, 10, 0));           // other sender: own stream
    TEST_ASSERT_TRUE(st.accept(a, 2, 5, 700000));       // forgotten after 10 min idle: new stream
    TEST_ASSERT_EQUAL_UINT64(1, st.restarts);
}

void test_streams_boot_id_decides_restarts() {
    StreamTracker st;
    StreamKey k = StreamKey::of(Topic::Other);
    TEST_ASSERT_TRUE(st.accept(k, 10, 1000, 0, 77u));
    TEST_ASSERT_FALSE(st.accept(k, 9, 2000, 1, 77u));   // same bid, lower seq: late, up ignored
    TEST_ASSERT_TRUE(st.accept(k, 0, 5000, 2, 78u));    // new bid: reboot even though up rose
    TEST_ASSERT_EQUAL_UINT64(1, st.restarts);
}

void test_streams_fixed_capacity_evicts_least_recent() {
    StreamTracker st;
    char name[16];
    for (int i = 0; i < StreamTracker::kMaxStreams + 3; ++i) {
        std::snprintf(name, sizeof name, "dash-%06x", i);
        TEST_ASSERT_TRUE(st.accept(StreamKey::of(Topic::CmdManual, name), 0, 0, i));
    }
    TEST_ASSERT_EQUAL_INT(StreamTracker::kMaxStreams, st.size());
    TEST_ASSERT_EQUAL_UINT64(3, st.evicted);
}

// ---------------------------------------------------------------------------- state machine (contract section 5)

void test_boot_holds_until_warmup_and_mode() {
    Rig g(fast_cfg());
    g.edge.on_link(true, 0);
    Wheels w = g.run_until(3000);
    TEST_ASSERT_EQUAL_INT((int)State::Boot, (int)g.edge.state);  // odour not ready
    TEST_ASSERT_EQUAL_DOUBLE(0.0, w.l);
    g.edge.set_odour_ready(true);
    g.run_until(3005);
    TEST_ASSERT_EQUAL_INT((int)State::Cloud, (int)g.edge.state);  // 2 s since connect: auto
}

void test_retained_estop_wins_before_moving() {
    Rig g(fast_cfg());
    g.edge.on_link(true, 0);
    g.edge.set_odour_ready(true);
    g.mode(Mode::Estop, true);
    g.run_until(100);
    TEST_ASSERT_EQUAL_INT((int)State::Estop, (int)g.edge.state);
    g.motor(0.8, 0.8);
    Wheels w = g.run_until(400);
    TEST_ASSERT_EQUAL_DOUBLE(0.0, w.l);
    TEST_ASSERT_EQUAL_INT((int)State::Estop, (int)g.edge.state);  // latched; no fallback either
    g.run_until(5000);
    TEST_ASSERT_EQUAL_INT((int)State::Estop, (int)g.edge.state);
    g.mode(Mode::Auto, false, "bot", 2);
    g.run_until(5005);
    TEST_ASSERT_EQUAL_INT((int)State::Cloud, (int)g.edge.state);
}

void test_watchdog_fallback_and_leaving_after_three_good_commands() {
    Rig g(fast_cfg());
    g.boot_to_cloud();
    g.motor(0.5, 0.5);
    g.run_until(g.t + 400);
    TEST_ASSERT_EQUAL_INT((int)State::Cloud, (int)g.edge.state);
    g.run_until(g.t + 200);  // > 500 ms since the last valid command
    TEST_ASSERT_EQUAL_INT((int)State::Fallback, (int)g.edge.state);
    TEST_ASSERT_EQUAL_INT(1, g.count_events(EventType::FallbackOn));
    g.motor(0.3, 0.3); g.run_until(g.t + 50);
    g.motor(0.3, 0.3); g.run_until(g.t + 50);
    g.edge.on_invalid(Topic::CmdMotor);  // resets the count
    g.motor(0.3, 0.3); g.run_until(g.t + 50);
    TEST_ASSERT_EQUAL_INT((int)State::Fallback, (int)g.edge.state);
    g.motor(0.3, 0.3); g.run_until(g.t + 50);
    g.motor(0.3, 0.3); g.run_until(g.t + 50);
    TEST_ASSERT_EQUAL_INT((int)State::Cloud, (int)g.edge.state);
    TEST_ASSERT_EQUAL_INT(1, g.count_events(EventType::FallbackOff));
}

void test_ttl_expiry_stops_the_motors() {
    Rig g(fast_cfg());
    g.boot_to_cloud();
    g.motor(0.6, 0.6, 100);
    Wheels w = g.run_until(g.t + 90);
    TEST_ASSERT_TRUE(w.l > 0.0);
    w = g.run_until(g.t + 10);   // exact deadline
    TEST_ASSERT_EQUAL_DOUBLE(0.0, w.l);
}

void test_link_loss_enters_fallback_and_wanders() {
    Rig g(fast_cfg());
    g.boot_to_cloud();
    g.edge.on_link(false, g.t);
    TEST_ASSERT_EQUAL_INT((int)State::Fallback, (int)g.edge.state);
    Wheels w = g.run_until(g.t + 1000);
    TEST_ASSERT_TRUE(w.l > 0.2 && w.r > 0.2);  // fallback_speed 0.4 +- curve
}

void test_sleep_and_its_timeout() {
    Rig g(fast_cfg());
    g.boot_to_cloud();
    CmdSleep s{0, 100, true, "dark"};
    g.edge.on_sleep(s, g.t);
    TEST_ASSERT_EQUAL_INT((int)State::Sleep, (int)g.edge.state);
    g.run_until(g.t + 15000);
    TEST_ASSERT_EQUAL_INT((int)State::Sleep, (int)g.edge.state);
    g.run_until(g.t + 10);
    TEST_ASSERT_NOT_EQUAL((int)State::Sleep, (int)g.edge.state);  // woke: brain gone
}

void test_obstacle_stop_blocks_forward_motion_only() {
    Rig g(fast_cfg());
    g.boot_to_cloud();
    g.static_distance = 10;
    g.edge.on_distance(10.0, 10.0, g.t);  // a valid close echo
    g.motor(0.5, 0.3);
    g.run_until(g.t + 200);
    // forward part removed, turning kept: (turn, -turn) with turn = 0.1 (Python: (0.1, -0.1))
    TEST_ASSERT_DOUBLE_WITHIN(1e-12, 0.1, g.edge.out.l);
    TEST_ASSERT_DOUBLE_WITHIN(1e-12, -0.1, g.edge.out.r);
    TEST_ASSERT_EQUAL_INT(1, g.count_events(EventType::Obstacle));
}

static void approach(Rig& g, double from_cm, double speed_cm_s, int steps) {
    double d = from_cm;
    for (int i = 0; i < steps; ++i) {
        g.t += 40;
        d -= speed_cm_s * 0.040;
        g.edge.on_distance(d, d, g.t);
        g.edge.update(g.t);
    }
}

void test_looming_escape_reverse_then_turn_with_latency() {
    Rig g(fast_cfg());
    g.boot_to_cloud();
    g.edge.on_distance(60.0, 60.0, g.t);
    approach(g, 60.0, 100.0, 6);  // 1 m/s toward us
    TEST_ASSERT_EQUAL_INT((int)State::Escape, (int)g.edge.state);
    TEST_ASSERT_TRUE(g.edge.out.l < 0 && g.edge.out.r < 0);  // reversing
    EdgeEvent ev;
    bool found = false;
    while (g.edge.pop_event(ev))
        if (ev.type == EventType::Escape) { found = true; break; }
    TEST_ASSERT_TRUE(found);
    TEST_ASSERT_TRUE(ev.has_lat);
    TEST_ASSERT_EQUAL_DOUBLE(1.0, ev.resp);
}

void test_an_object_appearing_is_not_looming() {
    Rig g(fast_cfg());
    g.boot_to_cloud();
    g.t += 40; g.edge.on_distance(200.0, 200.0, g.t); g.edge.update(g.t);
    g.t += 40; g.edge.on_distance(30.0, 30.0, g.t); g.edge.update(g.t);   // jump: 4250 cm/s
    g.t += 40; g.edge.on_distance(29.0, 29.0, g.t); g.edge.update(g.t);   // 25 cm/s: too slow
    TEST_ASSERT_NOT_EQUAL((int)State::Escape, (int)g.edge.state);
}

void test_habituation_weakens_then_stops_the_response() {
    Rig g(fast_cfg());
    g.boot_to_cloud();
    double last_resp = 2.0;
    int zero = 0;
    for (int k = 0; k < 8; ++k) {
        g.edge.on_distance(none, none, g.t);
        g.t += 1500;
        g.edge.update(g.t);
        g.edge.on_distance(60.0, 60.0, g.t);
        approach(g, 60.0, 100.0, 6);
        g.run_until(g.t + 1200);
        EdgeEvent ev;
        while (g.edge.pop_event(ev)) {
            if (ev.type != EventType::Escape) continue;
            TEST_ASSERT_TRUE(ev.resp <= last_resp);
            last_resp = ev.resp;
            if (ev.resp == 0.0) { ++zero; TEST_ASSERT_FALSE(ev.has_lat); }
        }
    }
    TEST_ASSERT_TRUE(zero > 0);
    TEST_ASSERT_TRUE(g.edge.hab_level() > 0.5);
}

void test_battery_cut_disables_the_motors() {
    Rig g(fast_cfg());
    g.boot_to_cloud();
    g.edge.on_battery(6.7, g.t);
    g.edge.on_battery(6.3, g.t);
    g.motor(0.6, 0.6);
    Wheels w = g.run_until(g.t + 100);
    TEST_ASSERT_EQUAL_DOUBLE(0.0, w.l);
    TEST_ASSERT_EQUAL_INT(2, g.count_events(EventType::LowBattery));
}

void test_estop_latch_and_stale_reflex_snapshot_with_full_queue() {
    ActuatorGate gate;
    StreamTracker streams;
    CmdMode early_stop{1, 100, Mode::Estop, "dash-3fa2c1"};
    CmdMode early_release{2, 200, Mode::Auto, "dash-3fa2c1"};
    TEST_ASSERT_TRUE(gate.receive_mode(early_stop, 100, true, streams, true));
    TEST_ASSERT_FALSE(gate.receive_mode(early_release, 200, false, streams, true));
    gate.set_link(true, FallbackWhy::MqttLost);
    TEST_ASSERT_TRUE(gate.receive_mode(early_release, 201, false, streams, true));
    TEST_ASSERT_TRUE(gate.finish_calibration(0));
    const auto queued_generation = gate.generation;
    uint64_t full_queue[64];
    for (auto& generation : full_queue) generation = queued_generation;
    TEST_ASSERT_TRUE(gate.permits(queued_generation));

    CmdMode stop{20, 2000, Mode::Estop, "bot"};
    TEST_ASSERT_TRUE(gate.receive_mode(stop, 200, false, streams));
    TEST_ASSERT_FALSE(gate.permits(queued_generation));
    TEST_ASSERT_FALSE(gate.permits(gate.generation));
    gate.set_link(false, FallbackWhy::WifiLost);
    gate.set_link(true, FallbackWhy::MqttLost);

    CmdMode release{19, 2000, Mode::Auto, "bot"};
    TEST_ASSERT_FALSE(gate.receive_mode(release, 250, true, streams));  // retained AUTO
    TEST_ASSERT_FALSE(gate.receive_mode(release, 255, false, streams, true)); // late live AUTO
    TEST_ASSERT_FALSE(gate.permits(gate.generation));
    release.seq = 21;
    TEST_ASSERT_TRUE(gate.receive_mode(release, 260, false, streams, true));
    TEST_ASSERT_EQUAL_UINT64(2, gate.stop_revision);  // second stop then release before reflex ran
    for (const auto generation : full_queue) TEST_ASSERT_FALSE(gate.permits(generation));
    TEST_ASSERT_TRUE(gate.permits(gate.generation));
    TEST_ASSERT_FALSE(gate.receive_mode(stop, 270, false, streams));  // old QoS redelivery
    TEST_ASSERT_TRUE(gate.receive_mode(stop, 275, true, streams));    // retained E-STOP wins
    TEST_ASSERT_FALSE(gate.permits(gate.generation));
}

void test_portal_calibration_and_serial_stop_gate() {
    ActuatorGate gate;
    TEST_ASSERT_FALSE(gate.permits(gate.generation));
    TEST_ASSERT_TRUE(gate.finish_calibration(0));
    const auto before_cal = gate.generation;
    gate.start_calibration();
    TEST_ASSERT_FALSE(gate.finish_calibration(0));  // concurrent obsolete calibration completion
    TEST_ASSERT_FALSE(gate.permits(gate.generation));
    TEST_ASSERT_TRUE(gate.finish_calibration(1));
    TEST_ASSERT_FALSE(gate.permits(before_cal));
    gate.select_mode(Mode::Estop);  // console stop uses this latch, with the same STBY lock
    TEST_ASSERT_FALSE(gate.permits(gate.generation));
    gate.select_mode(Mode::Manual);
    const auto before_portal = gate.generation;
    gate.enter_portal();
    TEST_ASSERT_FALSE(gate.permits(before_portal));
    TEST_ASSERT_FALSE(gate.permits(gate.generation));
}

void test_manual_deadline_and_delayed_queue_across_32bit_uptime() {
    Rig g;
    const int64_t base = INT64_C(4294967296) - 250;
    g.t = base;
    g.boot_to_cloud();
    g.mode(Mode::Manual, false, "bot");
    const auto arrived = g.t;
    CmdManual m{0, 600, .8, .8, 1000, 2, "dash-3fa2c1"};
    g.edge.on_manual(m, arrived + 100, arrived);
    g.t += 100;
    TEST_ASSERT_TRUE(g.run_until(arrived + 495).l > 0.0);
    TEST_ASSERT_TRUE(g.edge.update(arrived + 499).l > 0.0);
    TEST_ASSERT_EQUAL_DOUBLE(0.0, g.edge.update(arrived + 500).l);
    TEST_ASSERT_EQUAL_DOUBLE(0.0, g.edge.update(arrived + 501).l);
    m.seq = 1;
    g.edge.on_manual(m, arrived + 501, arrived);
    TEST_ASSERT_EQUAL_DOUBLE(0.0, g.edge.update(arrived + 510).l);
}

void test_invalid_stale_and_recovered_range_require_fresh_control() {
    Rig g;
    g.boot_to_cloud();
    g.motor(.8, .8, 500);
    TEST_ASSERT_TRUE(g.edge.update(g.t + 100).l > 0.0);
    g.edge.on_distance(none, 140.0, g.t + 101);
    TEST_ASSERT_EQUAL_DOUBLE(0.0, g.edge.update(g.t + 101).l);
    g.edge.on_distance(140.0, 140.0, g.t + 105);
    TEST_ASSERT_EQUAL_DOUBLE(0.0, g.edge.update(g.t + 106).l);
    CmdMotor fresh{2, 10000, .8, .8, 500, 2};
    g.edge.on_motor(fresh, g.t + 107);
    TEST_ASSERT_TRUE(g.edge.update(g.t + 305).l > 0.0);  // 200 ms since last echo
    TEST_ASSERT_EQUAL_DOUBLE(0.0, g.edge.update(g.t + 306).l);
    g.edge.on_link(false, g.t + 307);
    TEST_ASSERT_EQUAL_DOUBLE(0.0, g.edge.update(g.t + 320).l);  // fallback cannot go blind
    g.edge.on_distance(130.0, 130.0, g.t + 325);
    g.edge.update(g.t + 325);
    TEST_ASSERT_TRUE(g.edge.update(g.t + 350).l > 0.0);         // local fallback may resume
}

// ---------------------------------------------------------------------------- sensing

void test_odour_channel_baseline_and_scaling() {
    EdgeConfig c = fast_cfg();
    OdourChannel ch(c);
    int64_t t = 0;
    for (; t < 5000; t += 50) TEST_ASSERT_FALSE(ch.feed(0.5, t).has_value());
    TEST_ASSERT_TRUE(ch.feed(0.5, t).has_value());
    TEST_ASSERT_EQUAL_DOUBLE(0.5, *ch.baseline());
    Opt<double> v;
    for (int i = 0; i < 40; ++i) v = ch.feed(1.1, t += 50);  // +0.6 V -> 0.5
    TEST_ASSERT_DOUBLE_WITHIN(0.01, 0.5, *v);
}

void test_distance_filter_rejects_a_single_bad_reading() {
    EdgeConfig c;
    DistanceFilter f(c);
    f.feed(50.0, 0);
    f.feed(51.0, 40);
    TEST_ASSERT_EQUAL_DOUBLE(50.0, *f.feed(5.0, 80));      // median of 50, 51, 5
    TEST_ASSERT_FALSE(f.feed(none, 400).has_value());  // all older than 200 ms
}

void test_config_has_every_simulator_field() {
    TEST_ASSERT_EQUAL_INT(49, EdgeConfig::field_count());
    EdgeConfig c;
    TEST_ASSERT_TRUE(c.set("loom_ttc_ms", 650.0));
    TEST_ASSERT_EQUAL_DOUBLE(650.0, c.loom_ttc_ms);
    TEST_ASSERT_FALSE(c.set("no_such_field", 1.0));
}

void test_boot_bound_frame_and_authorization() {
    int64_t at = 0xffffffffLL;
    TEST_ASSERT_TRUE(current_frame(7, 7, at, at + 500, 500));
    TEST_ASSERT_FALSE(current_frame(8, 7, at, at + 1, 500));
    TEST_ASSERT_FALSE(current_frame(8, 0, at, at + 1, 500));
    TEST_ASSERT_FALSE(current_frame(7, 7, none, at + 1, 500));
    TEST_ASSERT_FALSE(current_frame(7, 7, at, at + 501, 500));
    ActuatorGate gate;
    StreamTracker streams;
    gate.set_link(true, FallbackWhy::MqttLost);
    CmdMode release{0, 0, Mode::Manual, "dash-000001", 7, 1};
    TEST_ASSERT_TRUE(gate.receive_mode(release, 0, true, streams, true));
    TEST_ASSERT_TRUE(gate.mode == Mode::Estop);
    TEST_ASSERT_FALSE(gate.receive_mode(release, 1, false, streams, false));
    TEST_ASSERT_TRUE(gate.receive_mode(release, 2, false, streams, true));
}

void test_partial_start_and_sustained_input() {
    for (int failure = 0; failure < 11; ++failure) {
        Startup state;
        for (int i = 0; i < 11; ++i) {
            state.record(i != failure);
            if (i >= 7) ++state.registered;
            if (i == 6) state.created = !state.failed;
            TEST_ASSERT_FALSE(state.ready());
        }
    }
    Startup state{4, true, false};
    TEST_ASSERT_TRUE(state.ready());
    int messages = 0;
    for (int step = 1; step <= 1000; ++step) {
        drain_inputs([] { return true; }, [&] { ++messages; });
        TEST_ASSERT_EQUAL_INT(step * 8, messages);
    }
}

void test_subscription_epoch_and_start_cleanup() {
    Subscriptions s;
    TEST_ASSERT_FALSE(s.add(-1, 0));
    for (int i = 1; i <= 5; ++i) TEST_ASSERT_TRUE(s.add(i, i == 3 || i == 4));
    TEST_ASSERT_FALSE(s.acknowledge(3, 128));
    TEST_ASSERT_FALSE(s.acknowledge(3, 0));
    TEST_ASSERT_FALSE(s.acknowledge(9, 0));
    for (int i = 5; i > 0; --i) {
        TEST_ASSERT_FALSE(s.ready());
        TEST_ASSERT_TRUE(s.acknowledge(i, i == 3 || i == 4));
    }
    TEST_ASSERT_TRUE(s.ready());
    TEST_ASSERT_FALSE(current_epoch(1, 2));
    TEST_ASSERT_FALSE(current_epoch(0, 0));
    TEST_ASSERT_TRUE(current_epoch(2, 2));
    for (int fail = 0; fail <= 3; ++fail) {
        int count = 0;
        int* client = fail ? &count : nullptr;
        bool started = start_client(client, [&] { return fail != 1; }, [&] { return fail != 2; },
                                    [&] { ++count; });
        TEST_ASSERT_EQUAL(fail == 3, started);
        TEST_ASSERT_EQUAL(started, client != nullptr);
        TEST_ASSERT_EQUAL_INT(fail == 1 || fail == 2, count);
    }
}

void test_telemetry_and_inhibited_pwm() {
    TEST_ASSERT_FALSE(fresh_telemetry(1, 2, 1, 50));
    TEST_ASSERT_FALSE(fresh_telemetry(1, 1, 50, 50));
    TEST_ASSERT_TRUE(fresh_telemetry(1, 1, 49, 50));
    Output out{{.8, .8}, {.2, .2}, {}, {51, 51}};
    out.enable(true);
    TEST_ASSERT_EQUAL_DOUBLE(.2, out.authorized.l);
    out.enable(false);
    TEST_ASSERT_FALSE(out.standby_high);
    TEST_ASSERT_EQUAL_DOUBLE(0, out.authorized.l);
    TEST_ASSERT_EQUAL_DOUBLE(51, out.pwm.l);
}

void setUp() {}
void tearDown() {}

int main() {
    UNITY_BEGIN();
    RUN_TEST(test_boot_bound_frame_and_authorization);
    RUN_TEST(test_partial_start_and_sustained_input);
    RUN_TEST(test_subscription_epoch_and_start_cleanup);
    RUN_TEST(test_telemetry_and_inhibited_pwm);
    RUN_TEST(test_py_round_matches_python);
    RUN_TEST(test_neumaier_sum_matches_python_312);
    RUN_TEST(test_streams_duplicates_loss_wrap_reboot_idle);
    RUN_TEST(test_streams_boot_id_decides_restarts);
    RUN_TEST(test_streams_fixed_capacity_evicts_least_recent);
    RUN_TEST(test_boot_holds_until_warmup_and_mode);
    RUN_TEST(test_retained_estop_wins_before_moving);
    RUN_TEST(test_watchdog_fallback_and_leaving_after_three_good_commands);
    RUN_TEST(test_ttl_expiry_stops_the_motors);
    RUN_TEST(test_link_loss_enters_fallback_and_wanders);
    RUN_TEST(test_sleep_and_its_timeout);
    RUN_TEST(test_obstacle_stop_blocks_forward_motion_only);
    RUN_TEST(test_looming_escape_reverse_then_turn_with_latency);
    RUN_TEST(test_an_object_appearing_is_not_looming);
    RUN_TEST(test_habituation_weakens_then_stops_the_response);
    RUN_TEST(test_battery_cut_disables_the_motors);
    RUN_TEST(test_estop_latch_and_stale_reflex_snapshot_with_full_queue);
    RUN_TEST(test_portal_calibration_and_serial_stop_gate);
    RUN_TEST(test_manual_deadline_and_delayed_queue_across_32bit_uptime);
    RUN_TEST(test_invalid_stale_and_recovered_range_require_fresh_control);
    RUN_TEST(test_odour_channel_baseline_and_scaling);
    RUN_TEST(test_distance_filter_rejects_a_single_bad_reading);
    RUN_TEST(test_config_has_every_simulator_field);
    return UNITY_END();
}
