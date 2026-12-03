#pragma once

#include "edge.h"

namespace flybot {

// Caller serializes changes, reads, and the physical STBY write with the same lock.
// An update invalidates the previous reflex snapshot even if multiple updates coalesce.
struct ActuatorGate {
    uint64_t generation = 0;
    uint64_t link_revision = 0;
    uint64_t mode_revision = 0;
    uint64_t stop_revision = 0;
    uint64_t calibration = 0;
    bool connected = false;
    bool portal = false;
    bool calibrating = true;
    bool mode_known = false;
    Mode mode = Mode::Auto;
    FallbackWhy link_loss = FallbackWhy::MqttLost;

    bool permits(uint64_t processed) const {
        return processed == generation && !portal && !calibrating && mode != Mode::Estop;
    }

    bool receive_mode(const CmdMode& msg, int64_t now, bool retained, StreamTracker& streams,
                      bool subscription_pending = false) {
        if (msg.m != Mode::Estop) {
            if (!connected && !subscription_pending) return false;
            if (mode == Mode::Estop && (retained || !connected)) return false;
        }
        auto key = StreamKey::of(Topic::CmdMode, msg.src);
        if (retained) streams.remember(key, msg.seq, msg.up, now);
        else if (!streams.accept(key, msg.seq, msg.up, now)) return false;
        return select_mode(msg.m);
    }

    bool select_mode(Mode next) {
        if (mode_known && mode == next) return false;
        mode = next;
        mode_known = true;
        ++mode_revision;
        if (next == Mode::Estop) ++stop_revision;
        ++generation;
        return true;
    }

    bool set_link(bool up, FallbackWhy why) {
        if (up == connected) return false;
        connected = up;
        link_loss = why;
        ++link_revision;
        ++generation;
        return true;
    }

    void start_calibration() {
        ++calibration;
        calibrating = true;
        ++generation;
    }

    bool finish_calibration(uint64_t completed) {
        if (completed != calibration || !calibrating) return false;
        calibrating = false;
        ++generation;
        return true;
    }

    void enter_portal() {
        portal = true;
        ++generation;
    }
};

}  // namespace flybot
