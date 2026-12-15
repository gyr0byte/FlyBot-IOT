// The reflex, sensor and UI tasks (plan step 6.5) and the shared state.
#include <esp_random.h>
#include <esp_system.h>
#include <esp_task_wdt.h>
#include <esp_timer.h>

#include "app.h"
#include "actuator_gate.h"
#include "config.h"
#include "hw.h"
#include "settings.h"
#include "py_compat.h"
#include "sensing.h"

using namespace flybot;
using namespace flybot::cfg;

namespace app {

portMUX_TYPE g_lock = portMUX_INITIALIZER_UNLOCKED;
Shared g_shared;
QueueHandle_t g_in = nullptr;
QueueHandle_t g_out = nullptr;
std::atomic<bool> g_status_request = true;
uint32_t g_bid = 1;
EdgeConfig g_cfg;
RttWindow g_rtt(RTT_WINDOW_MS), g_crtt(RTT_WINDOW_MS);
SentLog g_sent, g_pings;
std::atomic<bool> g_freeze = false;

namespace {
constexpr int kInputDepth = 64;
ActuatorGate gate;
Startup startup;
Sample latest{};
bool pending = false;
int64_t context_since = 0;

void inhibit() {
    hw::motor_standby(false);
    g_shared.output.enable(false);
    g_sent = SentLog{};
    pending = false;
}
StreamTracker mode_streams;
bool battery_seen = false, battery_inhibited = false;
}

int64_t now_ms() { return esp_timer_get_time() / 1000; }

const char* reset_reason() {
    switch (esp_reset_reason()) {
        case ESP_RST_POWERON: return "power_on";
        case ESP_RST_TASK_WDT:
        case ESP_RST_INT_WDT:
        case ESP_RST_WDT: return "watchdog";
        case ESP_RST_BROWNOUT: return "brownout";
        case ESP_RST_SW: return "software";
        case ESP_RST_PANIC: return "panic";
        default: return "other";
    }
}

void register_task() {
    const bool ok = esp_task_wdt_add(nullptr) == ESP_OK;
    portENTER_CRITICAL(&g_lock);
    startup.record(ok);
    ++startup.registered;
    portEXIT_CRITICAL(&g_lock);
    for (;;) {
        portENTER_CRITICAL(&g_lock);
        bool fail = startup.failed, ready = startup.ready();
        portEXIT_CRITICAL(&g_lock);
        if (fail) {
            request_portal();
            vTaskSuspend(nullptr);
            continue;
        }
        if (ready) return;
        vTaskDelay(1);
    }
}

void feed_watchdog() {
    if (esp_task_wdt_reset() != ESP_OK) request_portal();
}

bool post(const Input& in) {
    if (g_in && xQueueSend(g_in, &in, 0) == pdTRUE) return true;
    portENTER_CRITICAL(&g_lock);
    ++g_shared.input_drops;
    portEXIT_CRITICAL(&g_lock);
    return false;
}

void drop_output() {
    portENTER_CRITICAL(&g_lock);
    ++g_shared.output_drops;
    portEXIT_CRITICAL(&g_lock);
}
bool post(const Outgoing& out) {
    if (g_out && xQueueSend(g_out, &out, 0) == pdTRUE) return true;
    drop_output();
    return false;
}

void latch_stop() {
    portENTER_CRITICAL(&g_lock);
    gate.select_mode(Mode::Estop);
    inhibit();
    portEXIT_CRITICAL(&g_lock);
}

void request_calibration() {
    portENTER_CRITICAL(&g_lock);
    gate.start_calibration();
    inhibit();
    portEXIT_CRITICAL(&g_lock);
}

void request_portal() {
    portENTER_CRITICAL(&g_lock);
    if (!gate.portal) {
        gate.enter_portal();
        inhibit();
        g_shared.portal = true;
    }
    portEXIT_CRITICAL(&g_lock);
}

bool portal_requested() {
    portENTER_CRITICAL(&g_lock);
    bool requested = gate.portal;
    portEXIT_CRITICAL(&g_lock);
    return requested;
}

void set_link(bool up, FallbackWhy why) {
    portENTER_CRITICAL(&g_lock);
    if (gate.set_link(up, why)) {
        inhibit();
    }
    portEXIT_CRITICAL(&g_lock);
}

bool take_sample(Sample& sample) {
    portENTER_CRITICAL(&g_lock);
    bool send = pending && gate.connected &&
                fresh_telemetry(latest.generation, gate.generation, now_ms() - latest.at, SENSORS_PERIOD_MS);
    if (send) {
        sample = latest;
        g_sent.sent(sample.seq, sample.at);
    } else if (pending) ++g_shared.telemetry_drops;
    pending = false;
    portEXIT_CRITICAL(&g_lock);
    return send;
}

void receive_mode(const CmdMode& msg, int64_t now, bool retained) {
    portENTER_CRITICAL(&g_lock);
    auto at = g_sent.lookup(msg.rs);
    bool current = current_frame(g_bid, msg.bid, at, now, g_cfg.watchdog_ms) && *at > context_since;
    if (gate.receive_mode(msg, now, retained, mode_streams, current)) inhibit();
    portEXIT_CRITICAL(&g_lock);
}

void receive_command(Input in) {
    const bool motion = in.kind == Input::Motor || in.kind == Input::Manual;
    portENTER_CRITICAL(&g_lock);
    bool accept = gate.connected && !gate.portal && gate.mode != Mode::Estop;
    in.generation = gate.generation;
    if (accept && motion) {
        auto rs = in.kind == Input::Motor ? in.motor.rs : in.manual.rs;
        auto sent = g_sent.lookup(rs);
        bool motor = in.kind == Input::Motor;
        auto bid = motor ? in.motor.bid : in.manual.bid;
        accept = current_frame(g_bid, bid, sent, in.received, g_cfg.watchdog_ms) && *sent > context_since;
        bool zero = motor ? !in.motor.l && !in.motor.r : !in.manual.l && !in.manual.r;
        if (!accept && zero && gate.mode == (motor ? Mode::Auto : Mode::Manual)) {
            ++gate.generation;
            ++gate.cancel_revision;
            inhibit();
        }
        if (accept) {
            in.sensor_at = *sent;
            if (in.kind == Input::Motor && g_sent.answered(rs))
                g_crtt.add(in.received, static_cast<double>(in.received - *sent));
        }
    }
    portEXIT_CRITICAL(&g_lock);
    if (accept) post(in);
}

// ============================================================================ reflex task

namespace {

double rand01(void*) { return esp_random() / 4294967296.0; }  // [0, 1)

void apply(Edge& e, const Input& in, int64_t now) {
    const bool current_sensor = in.sensor_at > e.command_context_since() &&
                                now - in.sensor_at <= g_cfg.watchdog_ms;
    switch (in.kind) {
        case Input::Motor:
            e.on_motor(in.motor, now, in.received, current_sensor);
            break;
        case Input::Manual:
            if (current_sensor) e.on_manual(in.manual, now, in.received);
            break;
        case Input::Sleep:
            if (in.received > e.command_context_since() && now - in.received <= g_cfg.watchdog_ms)
                e.on_sleep(in.sleep, now);
            break;
        case Input::Invalid: e.on_invalid(in.topic); break;
    }
}

bool output_allowed(const Edge& edge, const ActuatorGate& processed) {
#ifdef FLYBOT_PRODUCTION
    if (!clock_ready()) return false;
#endif
    return startup.ready() && gate.permits(processed.generation) && battery_seen && !battery_inhibited &&
           edge.motion_allowed(now_ms());
}

}  // namespace

void reflex_task(void*) {
    register_task();
    static Edge edge(g_cfg, rand01);
    static DistanceFilter dist(g_cfg);
    TickType_t wake = xTaskGetTickCount();
    int64_t next_trigger = 0, last_echo_end_us = 0, last_start_us = 0;
    uint32_t loop_max = 0, period_max = 0, overruns = 0, loops = 0, escapes = 0;
    double last_lat = 0;
    Opt<double> raw_last, filt_last;
    ActuatorGate processed;

    for (;;) {
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(CONTROL_PERIOD_MS));
        int64_t t0 = esp_timer_get_time();
        if (last_start_us) {
            uint32_t period = static_cast<uint32_t>(t0 - last_start_us);
            if (period > period_max) period_max = period;
            if (period > 2000u * CONTROL_PERIOD_MS) ++overruns;   // a step more than twice late
        }
        last_start_us = t0;
        int64_t now = t0 / 1000;

        portENTER_CRITICAL(&g_lock);
        const ActuatorGate current = gate;
        const bool has_voltage = battery_seen;
        const double volts = g_shared.bat;
        portEXIT_CRITICAL(&g_lock);
        if (current.generation != processed.generation) {
            edge.invalidate_motion(now);
            if (current.cancel_revision != processed.cancel_revision) edge.cancel_drive(now);
            if (current.stop_revision != processed.stop_revision)
                edge.on_authorized_mode(Mode::Estop, now);
            if (current.link_revision != processed.link_revision) {
                if (current.link_revision - processed.link_revision > 1)
                    edge.on_link(false, now, current.link_loss);
                edge.on_link(current.connected, now, current.link_loss);
            }
            if (current.mode_revision != processed.mode_revision)
                edge.on_authorized_mode(current.mode, now);
            edge.set_odour_ready(!current.calibrating);
            processed = current;
        }
        if (has_voltage) edge.on_battery(volts, now);

        Input in;
        drain_inputs([&] { return xQueueReceive(g_in, &in, 0) == pdTRUE; }, [&] {
            if (in.generation == processed.generation) apply(edge, in, now);
        });

        Opt<double> raw;
        int64_t echo_end = 0;
        if (hw::us_poll(raw, echo_end)) {           // the reflex owns the ultrasonic sensor
            Opt<double> filt = dist.feed(raw, now);
            edge.on_distance(raw, filt, now);
            last_echo_end_us = echo_end;
            raw_last = raw;
            filt_last = filt;
        }
        if (now >= next_trigger) {
            hw::us_trigger();
            next_trigger = now + US_PERIOD_MS;
        }

        Wheels w = edge.update(now);
        portENTER_CRITICAL(&g_lock);
        bool enable = (w.l != 0.0 || w.r != 0.0) && output_allowed(edge, processed);
        if (!enable) { hw::motor_standby(false); g_shared.output.enable(false); }
        portEXIT_CRITICAL(&g_lock);
        Wheels pwm = hw::motor_pwm(enable ? w : Wheels{0, 0});
        portENTER_CRITICAL(&g_lock);
        enable = enable && output_allowed(edge, processed);
        hw::motor_standby(enable);
        context_since = edge.command_context_since();
        auto& output = g_shared.output;
        output.demand = edge.demand;
        output.mixed = w;
        output.pwm = pwm;
        output.enable(enable);
        portEXIT_CRITICAL(&g_lock);
        int64_t motors_us = esp_timer_get_time();

        EdgeEvent ev;
        while (edge.pop_event(ev)) {
            if (ev.type == EventType::Escape && ev.has_lat) {
                // Software timing ends after the standby decision, even under inhibition.
                ev.lat = py_round((motors_us - last_echo_end_us) / 1000.0, 1);
                last_lat = ev.lat;
                ++escapes;
            }
            Outgoing o{};
            o.kind = Outgoing::Event;
            o.ev = ev;
            o.up = now;
            post(o);
        }
        if (edge.status_dirty) {   // state or mode changed: the comms task publishes status
            edge.status_dirty = false;
            g_status_request = true;
        }

        uint32_t dt = static_cast<uint32_t>(esp_timer_get_time() - t0);
        if (dt > loop_max) loop_max = dt;
        ++loops;
        const double hab = edge.hab_level(now);
        portENTER_CRITICAL(&g_lock);
        g_shared.st = edge.state;
        g_shared.m = edge.mode;
        g_shared.hab = hab;
        g_shared.battery_cut = edge.battery_cut;
        g_shared.dist_raw = edge.valid_range(now) ? raw_last : none;
        g_shared.dist = edge.valid_range(now) ? filt_last : none;
        g_shared.loops = loops;
        g_shared.loop_max_us = loop_max;
        g_shared.period_max_us = period_max;
        g_shared.overruns = overruns;
        g_shared.escapes = escapes;
        g_shared.last_lat_ms = last_lat;
        portEXIT_CRITICAL(&g_lock);

        if (!g_freeze) feed_watchdog();
    }
}

// ============================================================================ sensor task

void sensor_task(void*) {
    register_task();
    static OdourChannel odour0(g_cfg), odour1(g_cfg);
    OdourChannel* odour[2] = {&odour0, &odour1};
    static BatteryMonitor battery(g_cfg);
    msg::SeqCounter seq;
    uint64_t calibration = 0;
    TickType_t wake = xTaskGetTickCount();
    for (;;) {
        vTaskDelayUntil(&wake, pdMS_TO_TICKS(SENSORS_PERIOD_MS));
        int64_t now = now_ms();
        portENTER_CRITICAL(&g_lock);
        uint64_t requested = gate.calibration;
        portEXIT_CRITICAL(&g_lock);
        if (requested != calibration) {
            odour0.restart();
            odour1.restart();
            calibration = requested;
        }
        double v[2] = {hw::mq3_volts(0), hw::mq3_volts(1)};
        Opt<double> ol = odour[0]->feed(v[0], now), orr = odour[1]->feed(v[1], now);
        bool ready = odour0.ready() && odour1.ready();
        Opt<double> lt = hw::light();
        double bat = battery.feed(hw::battery_volts());

        Opt<double> d;
        portENTER_CRITICAL(&g_lock);
        if (ready && gate.finish_calibration(calibration)) inhibit();
        if (gate.calibrating) ol = orr = none;
        battery_seen = true;
        if (bat < g_cfg.battery_cutoff_v) {
            battery_inhibited = true;
            inhibit();
        }
        g_shared.ol = ol;
        g_shared.orr = orr;
        g_shared.lt = lt;
        g_shared.bat = bat;
        g_shared.mq3_v[0] = v[0];
        g_shared.mq3_v[1] = v[1];
        g_shared.baseline[0] = odour0.baseline().value_or(0.0);
        g_shared.baseline[1] = odour1.baseline().value_or(0.0);
        g_shared.odour_ready = !gate.calibrating;
        d = g_shared.dist;
        const auto generation = gate.generation;
        portEXIT_CRITICAL(&g_lock);

        if (mqtt_connected()) {
            Sample sample{generation, now, seq.next(msg::Out::Sensors)};
            msg::Header h{sample.seq, now, g_bid};
            sample.len = msg::build_sensors(sample.payload, sizeof sample.payload, h, ol, orr, d, lt, bat);
            portENTER_CRITICAL(&g_lock);
            if (pending) ++g_shared.telemetry_drops;
            latest = sample;
            pending = sample.len != 0;
            portEXIT_CRITICAL(&g_lock);
        }
        feed_watchdog();
    }
}

// ============================================================================ UI task

void ui_task(void*) {
    register_task();
    Debouncer reward(BUTTON_DEBOUNCE_MS), punish(BUTTON_DEBOUNCE_MS);
    Buzzer buzzer;
    buzzer.play(Tune::Boot, now_ms());
    State last_st = State::Boot;
    bool last_mqtt = false, last_low = false, last_cut = false, last_portal = false;
    int64_t next_low_beep = 0, chord_since = 0;
    bool chord = false;
    for (;;) {
        int64_t now = now_ms();
        Shared s;
        portENTER_CRITICAL(&g_lock);
        s = g_shared;
        portEXIT_CRITICAL(&g_lock);
        bool low = s.bat > 0.5 && s.bat < g_cfg.battery_low_v;   // 0 = not measured yet

        // sounds: escape, Wi-Fi/MQTT lost and back, low battery (repeated every 30 s), cut-off, portal
        if (s.st == State::Escape && last_st != State::Escape) buzzer.play(Tune::Escape, now);
        if (s.mqtt_up != last_mqtt && !s.portal) buzzer.play(s.mqtt_up ? Tune::Connected : Tune::WifiLost, now);
        if (s.battery_cut && !last_cut) buzzer.play(Tune::Cutoff, now);
        else if (low && !s.battery_cut && (!last_low || now >= next_low_beep)) {
            buzzer.play(Tune::LowBattery, now);
            next_low_beep = now + 30000;
        }
        if (s.portal && !last_portal) buzzer.play(Tune::Portal, now);
        last_st = s.st;
        last_mqtt = s.mqtt_up;
        last_low = low;
        last_cut = s.battery_cut;
        last_portal = s.portal;

        // buttons -> reward topic (src "btn"), sent on release. Both buttons together are a chord, not a
        // reward: held for 3 s within the first minute after boot it opens the setup portal. (The buttons
        // are on GPIO 14 / 15, which must not be held low while the chip boots, so no power-on gesture.)
        bool was_good = reward.pressed(), was_bad = punish.pressed();
        reward.update(hw::reward_pressed(), now);
        punish.update(hw::punish_pressed(), now);
        bool both = reward.pressed() && punish.pressed();
        if (both) {
            chord = true;
            if (!chord_since) chord_since = now;
            if (now - chord_since >= PORTAL_HOLD_MS && now < PORTAL_HOLD_WINDOW_MS && !s.portal) request_portal();
        } else {
            chord_since = 0;
        }
        bool released_good = was_good && !reward.pressed(), released_bad = was_bad && !punish.pressed();
        if ((released_good || released_bad) && !chord) {
            Outgoing o{};
            o.kind = Outgoing::Reward;
            o.r = released_good ? 1 : -1;
            o.up = now;
            if (s.mqtt_up && post(o)) buzzer.play(released_good ? Tune::Reward : Tune::Punish, now);
            else buzzer.play(Tune::Error, now);
        }
        if (!reward.pressed() && !punish.pressed()) chord = false;

        hw::led(mood_color(MoodInput{s.st, s.m, s.mqtt_up, low, s.battery_cut, s.portal}, now));
        // on-board LED: on = MQTT connected, slow blink = Wi-Fi only, fast blink = no Wi-Fi
        bool on = s.mqtt_up ? true : s.wifi_up ? (now % 1000) < 500 : (now % 250) < 125;
        hw::status_led(s.portal ? (now % 1000) < 100 || ((now % 1000) > 200 && (now % 1000) < 300) : on);
        hw::tone(buzzer.freq(now));
        feed_watchdog();
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

// ============================================================================ start

void start_tasks() {
    g_in = xQueueCreate(kInputDepth, sizeof(Input));
    g_out = xQueueCreate(32, sizeof(Outgoing));
    const bool ok = g_in && g_out &&
        xTaskCreatePinnedToCore(reflex_task, "reflex", 6144, nullptr, configMAX_PRIORITIES - 2, nullptr, 1) == pdPASS &&
        xTaskCreatePinnedToCore(sensor_task, "sensor", 6144, nullptr, 10, nullptr, 1) == pdPASS &&
        xTaskCreatePinnedToCore(ui_task, "ui", 4096, nullptr, 4, nullptr, 1) == pdPASS &&
        xTaskCreatePinnedToCore(comms_task, "comms", 8192, nullptr, 6, nullptr, 0) == pdPASS;
    portENTER_CRITICAL(&g_lock);
    startup.created = ok;
    startup.record(ok);
    portEXIT_CRITICAL(&g_lock);
    if (!ok) request_portal();
}

}  // namespace app
