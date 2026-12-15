#pragma once
#include <cstdint>
#include "edge.h"

namespace flybot {
constexpr int kInputBudget = 8;

template<class Next, class Apply>
void drain_inputs(Next next, Apply apply) {
    for (int i = 0; i < kInputBudget && next(); ++i) apply();
}

struct Startup {
    unsigned registered = 0;
    bool created = false, failed = false;

    bool record(bool success) {
        if (!success) failed = true;
        return !failed;
    }
    bool ready() const { return created && registered == 4 && !failed; }
};

inline bool current_epoch(uint32_t event, uint32_t active) { return event && event == active; }

template<class Handle, class Register, class Start, class Destroy>
bool start_client(Handle& client, Register attach, Start start, Destroy destroy) {
    if (!client) return false;
    if (attach() && start()) return true;
    destroy();
    client = nullptr;
    return false;
}

struct Subscriptions {
    int ids[5]{};
    int qos[5]{};
    unsigned count = 0, pending = 0;

    bool add(int id, int quality) {
        if (id <= 0 || count >= 5) return false;
        for (unsigned i = 0; i < count; ++i) if (ids[i] == id) return false;
        ids[count] = id;
        qos[count] = quality;
        pending |= 1u << count++;
        return true;
    }
    bool acknowledge(int id, int granted) {
        for (unsigned i = 0; i < count; ++i) {
            if (ids[i] != id) continue;
            if (granted != qos[i]) return false;
            pending &= ~(1u << i);
            return true;
        }
        return false;
    }
    bool ready() const { return count == 5 && !pending; }
};

inline bool current_frame(uint32_t boot, uint32_t bid, Opt<int64_t> issued, int64_t now, int64_t limit) {
    return bid && bid == boot && issued && now >= *issued && now - *issued <= limit;
}

inline bool fresh_telemetry(uint64_t generation, uint64_t current, int64_t age, int64_t period) {
    return generation == current && age >= 0 && age < period;
}

struct Output {
    Wheels demand{}, mixed{}, authorized{}, pwm{};
    bool standby_high = false;

    void enable(bool active) {
        standby_high = active;
        authorized = active ? mixed : Wheels{0, 0};
    }
};
}  // namespace flybot
